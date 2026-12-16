using System;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;

// Draw the Xync mark at each shell icon size, then pack the PNG layers in an ICO.
static class IconBuilder
{
    static byte[] Draw(int size)
    {
        using (var bitmap = new Bitmap(size, size))
        using (var g = Graphics.FromImage(bitmap))
        using (var path = new GraphicsPath())
        using (var bg = new LinearGradientBrush(new Point(15, 5), new Point(205, 255),
                                                Color.FromArgb(167, 130, 255), Color.FromArgb(88, 39, 196)))
        using (var mark = new Pen(Color.White, 27))
        using (var shade = new Pen(Color.FromArgb(210, 192, 255), 27))
        using (var png = new MemoryStream())
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.ScaleTransform(size / 256f, size / 256f);
            path.AddArc(6, 6, 112, 112, 180, 90);
            path.AddArc(138, 6, 112, 112, 270, 90);
            path.AddArc(138, 138, 112, 112, 0, 90);
            path.AddArc(6, 138, 112, 112, 90, 90);
            path.CloseFigure();
            g.FillPath(bg, path);
            mark.StartCap = mark.EndCap = shade.StartCap = shade.EndCap = LineCap.Round;
            g.DrawLine(shade, 75, 75, 181, 181);
            g.DrawLine(mark, 75, 181, 181, 75);
            bitmap.Save(png, ImageFormat.Png);
            return png.ToArray();
        }
    }

    static void Main(string[] args)
    {
        int[] sizes = { 16, 20, 24, 32, 40, 48, 64, 128, 256 };
        using (var writer = new BinaryWriter(File.Create(args[0])))
        {
            var layers = Array.ConvertAll(sizes, Draw);
            int offset = 6 + 16 * sizes.Length;
            writer.Write((ushort)0);
            writer.Write((ushort)1);
            writer.Write((ushort)sizes.Length);
            for (int i = 0; i < sizes.Length; i++)
            {
                writer.Write((byte)sizes[i]);
                writer.Write((byte)sizes[i]);
                writer.Write((ushort)0);
                writer.Write((ushort)1);
                writer.Write((ushort)32);
                writer.Write(layers[i].Length);
                writer.Write(offset);
                offset += layers[i].Length;
            }
            foreach (var layer in layers) writer.Write(layer);
        }
    }
}
