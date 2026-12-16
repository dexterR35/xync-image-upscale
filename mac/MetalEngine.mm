// Xync for Intel Mac. No Python ML runtime, CUDA, or graphics translation layer.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>
#include "Convolve.metal"

using std::vector;
using std::string;
using std::runtime_error;
using Byte = unsigned char;
constexpr int layers = 34, tile = 256, halo = layers; // each 3x3 convolution expands the receptive field by one

static Shape shape(int i, int w, int h) {
    return {w, h, i == 0 ? 3 : 64, i == layers-1 ? 48 : 64};
}

static int paramBytes(Shape s) {
    return (s.inputs * 9 + 2) * s.outputs * int(sizeof(float));
}

static NSData *readFile(const char *file, size_t required) {
    NSData *data = [NSData dataWithContentsOfFile:[NSString stringWithUTF8String:file]];
    if (!data || [data length] != required) throw runtime_error("Missing or incomplete image or model.");
    return data;
}

static void require(bool success, NSError *error, const char *description) {
    if (!success) throw runtime_error(string(description) + (error ? " " + string(error.localizedDescription.UTF8String) : ""));
}

struct Network {
    bool reference;
    NSData *weights;
    id<MTLDevice> device;
    id<MTLCommandQueue> queue;
    id<MTLComputePipelineState> pipeline;
    id<MTLBuffer> parameters;

    Network(const char *model, const char *library, bool ref) : reference(ref) {
        size_t count = 0;
        for (int i=0; i<layers; i++) count += paramBytes(shape(i,0,0));
        weights = readFile(model, count);
        if (reference) return;
        // An iMac may enumerate its low-power Intel GPU before the discrete Radeon.
        int best = -1;
        for (id<MTLDevice> candidate in MTLCopyAllDevices()) {
            int rank = candidate.isLowPower ? 0 : 1;
            if ([candidate.name localizedCaseInsensitiveContainsString:@"Radeon"]) rank = 2;
            if ([candidate.name localizedCaseInsensitiveContainsString:@"5700 XT"]) rank = 3;
            if (rank > best) { best = rank; device = candidate; }
        }
        if (!device) throw runtime_error("No Metal GPU found on this Mac.");
        queue = [device newCommandQueue];
        NSError *err = nil;
        NSURL *url = [NSURL fileURLWithPath:[NSString stringWithUTF8String:library]];
        id<MTLLibrary> lib = [device newLibraryWithURL:url error:&err];
        require(lib != nil, err, "Metal library could not load.");
        id<MTLFunction> fn = [lib newFunctionWithName:@"xyncConv"];
        require(fn != nil, nil, "Missing convolution kernel.");
        pipeline = [device newComputePipelineStateWithFunction:fn error:&err];
        require(pipeline != nil, err, "Metal kernel could not compile.");
        parameters = [device newBufferWithBytes:weights.bytes length:count options:MTLResourceStorageModeManaged];
        require(queue != nil && parameters != nil, nil, "Metal memory allocation failed.");
    }

    // Same SIMD math as the shader for a small CI fixture, never used as a fallback.
    void referencePass(int w, int h, const float *src, float *result) {
        if (w*h > 1024) throw runtime_error("Reference test limited to 1024 pixels.");
        vector<float4> a(w*h*16), b(w*h*16);
        const float4 *params = (const float4 *)weights.bytes;
        for (int i=0; i<layers; i++) {
            Shape s = shape(i,w,h);
            for (int y=0; y<h; y+=2)
                for (int x=0; x<w; x+=2)
                    for (int o=0; o<s.outputs/4; o++)
                        convolve(src, b.data(), params, s, x, y, o);
            a.swap(b);
            src = (const float *)a.data();
            params += paramBytes(s)/sizeof(float4);
        }
        memcpy(result, src, w*h*48*sizeof(float));
    }

    void infer(int w, int h, const float *src, float *result) {
        if (reference) { referencePass(w,h,src,result); return; }
        NSUInteger plane = w*h*sizeof(float);
        id<MTLBuffer> input = [device newBufferWithBytes:src length:plane*3 options:MTLResourceStorageModeShared];
        id<MTLBuffer> output = [device newBufferWithLength:plane*48 options:MTLResourceStorageModeShared];
        id<MTLBuffer> a = [device newBufferWithLength:plane*64 options:MTLResourceStorageModePrivate];
        id<MTLBuffer> b = [device newBufferWithLength:plane*64 options:MTLResourceStorageModePrivate];
        require(input && output && a && b, nil, "Metal could not allocate a tile.");
        id<MTLCommandBuffer> command = [queue commandBuffer];
        require(command != nil, nil, "Metal queue unavailable.");
        NSUInteger offset = 0;
        for (int i=0; i<layers; i++) {
            Shape s = shape(i,w,h);
            id<MTLComputeCommandEncoder> encoder = [command computeCommandEncoder];
            require(encoder != nil, nil, "Could not encode the Metal operation.");
            [encoder setComputePipelineState:pipeline];
            [encoder setBuffer:(i == 0 ? input : a) offset:0 atIndex:0];
            [encoder setBuffer:(i == layers-1 ? output : b) offset:0 atIndex:1];
            [encoder setBuffer:parameters offset:offset atIndex:2];
            [encoder setBytes:&s length:sizeof(s) atIndex:3];
            [encoder dispatchThreadgroups:MTLSizeMake((w+15)/16,(h+15)/16,s.outputs/4)
                     threadsPerThreadgroup:MTLSizeMake(8,8,1)];
            [encoder endEncoding];
            id<MTLBuffer> previous = a;
            a = b;
            b = previous;
            offset += paramBytes(s);
        }
        [command commit];
        [command waitUntilCompleted];
        require(command.status == MTLCommandBufferStatusCompleted, command.error, "Metal processing failed.");
        memcpy(result, output.contents, plane*48);
    }
};

static void render(Network &net, const Byte *pixels, int width, int height, int scale, const char *path) {
    int done = 0, total = ((width+tile-1)/tile) * ((height+tile-1)/tile);
    vector<Byte> output(size_t(width)*height*scale*scale*3);
    for (int top=0; top<height; top+=tile) for (int left=0; left<width; left+=tile) {
      @autoreleasepool {
        int x0 = std::max(0,left-halo), x1 = std::min(width,left+tile+halo);
        int y0 = std::max(0,top-halo), y1 = std::min(height,top+tile+halo);
        int w = x1-x0, h = y1-y0;
        vector<float> input(w*h*3), residual(w*h*48);
        for (int y=0; y<h; y++) {
            const Byte *row = pixels + ((y+y0)*width+x0)*3;
            for (int x=0; x<w*3; x++) input[y*w*3+x] = row[x]/255.f;
        }
        net.infer(w,h,input.data(),residual.data());
        // PyTorch PixelShuffle maps c*16 + dy*4 + dx onto a 4x4 residual.
        // Add the original RGB value and integrate subpixels for 1x and 2x.
        const int area = 4/scale;
        for (int y=top; y<std::min(top+tile,height); ++y)
            for (int x=left; x<std::min(left+tile,width); ++x) {
                int p = (y-y0)*w + x-x0;
                for (int sy=0; sy<scale; ++sy) for (int sx=0; sx<scale; ++sx) {
                    int dst = ((y*scale+sy)*width*scale+x*scale+sx)*3;
                    for (int c=0; c<3; ++c) {
                        float sum = 0;
                        for (int v=0; v<area; ++v) for (int u=0; u<area; ++u) {
                            float value = input[3*p+c] + residual[48*p+16*c+(sy*area+v)*4+sx*area+u];
                            if (!std::isfinite(value)) throw runtime_error("Invalid model output.");
                            sum += std::clamp(value,0.f,1.f);
                        }
                        output[dst+c] = Byte(std::lround(sum*255/(area*area)));
                    }
                }
            }
        std::cout << "TILE " << ++done << " " << total << std::endl;
      }
    }
    std::ofstream out(path,std::ios::binary);
    out.write((const char *)output.data(),output.size());
    out.close();
    if (!out) throw runtime_error("Could not save result. Check disk space.");
}

int main(int argc, char **argv) {
    @autoreleasepool {
        try {
            if (argc != 9 || (string(argv[1])!="--metal" && string(argv[1])!="--reference"))
                throw runtime_error("Expected mode, weights, library, input, output, width, height, scale.");
            int w = std::stoi(argv[6]), h = std::stoi(argv[7]), scale = std::stoi(argv[8]);
            if (w<1 || h<1 || w>=25000 || h>=25000 || (scale!=1 && scale!=2 && scale!=4)
                || w*h>16000000 || int64_t(w)*h*scale*scale>64000000) throw runtime_error("Invalid dimensions.");
            Network net(argv[2],argv[3],string(argv[1])=="--reference");
            std::cout << "DEVICE " << (net.reference ? "SIMD reference" : net.device.name.UTF8String) << std::endl;
            NSData *pixels = readFile(argv[4],size_t(w)*h*3);
            render(net, (const Byte *)pixels.bytes, w,h,scale,argv[5]);
            return 0;
        } catch (const std::exception &error) {
            std::cerr << error.what() << std::endl;
            return 1;
        }
    }
}
