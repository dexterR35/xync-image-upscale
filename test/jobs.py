import json, time, io, urllib.request
from PIL import Image, ImageDraw
def api(endpoint, data=None):
    if isinstance(data,dict):
        data=json.dumps(data).encode()
    request=urllib.request.Request('http://127.0.0.1:17812/'+endpoint, data=data, headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(request) as response:
        return json.load(response)
image=api('upload',open('test/input.png','rb').read())['image']
mask=Image.new('RGBA',(280,192))
ImageDraw.Draw(mask).ellipse((30,20,180,120),fill='white')
stream=io.BytesIO()
mask.save(stream,format='PNG')
key=api('mask',stream.getvalue())['mask']
job=api('jobs',{'image':image,'factor':'2','mask':key,'creativity':5,'creativity_protect':2,'chroma_denoise':True})
other=api('jobs',{'image':image,'factor':'1'})
print(api('jobs/'+other['id']+'/cancel',{}))
for ident in (job,other):
    for attempt in range(90):
        status=api('jobs/'+ident['id'])
        if status['state'] not in ['queued','running']:
            print(status)
            break
        time.sleep(1)

