// Rasterize UV face IDs or the first visible reciprocal camera depth at pixel centres.
using System;
using System.IO;

class AtlasRaster {
    static T[] Read<T>(string file) where T : struct {
        byte[] bytes=File.ReadAllBytes(file);
        T[] result=new T[bytes.Length/4];
        Buffer.BlockCopy(bytes,0,result,0,bytes.Length);
        return result;
    }
    static void Main(string[] args) {
        bool uv=args[0]=="uv";
        int width=int.Parse(args[4]), height=int.Parse(args[5]);
        int[] faces=Read<int>(args[1]);
        float[] vertices=Read<float>(args[2]);
        float[] depth=uv ? null : new float[checked(width*height)];
        int[] ids=uv ? new int[checked(width*height)] : null;
        int stride=uv ? 2 : 3;
        for(int k=0;k<faces.Length;k+=3) {
            int a=stride*faces[k], b=stride*faces[k+1], c=stride*faces[k+2];
            double ax=vertices[a],ay=vertices[a+1],bx=vertices[b],by=vertices[b+1],cx=vertices[c],cy=vertices[c+1];
            double za=1,zb=1,zc=1;
            if(!uv) {
                if(vertices[a+2]<=0 || vertices[b+2]<=0 || vertices[c+2]<=0) continue;
                za=1.0/vertices[a+2];zb=1.0/vertices[b+2];zc=1.0/vertices[c+2];
            }
            double dx=bx-ax,dy=by-ay,ex=cx-ax,ey=cy-ay,det=dx*ey-dy*ex;
            if(Math.Abs(det)<1e-12) continue;
            int x0=(int)Math.Ceiling(Math.Max(0,Math.Min(width,Math.Min(ax,Math.Min(bx,cx)))));
            int x1=(int)Math.Floor(Math.Min(width-1,Math.Max(-1,Math.Max(ax,Math.Max(bx,cx)))));
            int y0=(int)Math.Ceiling(Math.Max(0,Math.Min(height,Math.Min(ay,Math.Min(by,cy)))));
            int y1=(int)Math.Floor(Math.Min(height-1,Math.Max(-1,Math.Max(ay,Math.Max(by,cy)))));
            for(int y=y0;y<=y1;y++) for(int x=x0;x<=x1;x++) {
                double v=((x-ax)*ey-(y-ay)*ex)/det,w=(dx*(y-ay)-dy*(x-ax))/det,u=1-v-w;
                if(Math.Min(u,Math.Min(v,w)) < -0.000001) continue;
                int index=y*width+x;
                if(uv) ids[index]=k/3+1;
                else {
                    float z=(float)(za*u+zb*v+zc*w);
                    if(z>depth[index]) depth[index]=z;
                }
            }
        }
        Array buffer=uv ? (Array)ids : (Array)depth;
        using(FileStream stream=File.Create(args[3])) {
            byte[] chunk=new byte[65536];
            for(int offset=0;offset<Buffer.ByteLength(buffer);offset+=chunk.Length) {
                int amount=Math.Min(chunk.Length,Buffer.ByteLength(buffer)-offset);
                Buffer.BlockCopy(buffer,offset,chunk,0,amount);stream.Write(chunk,0,amount);
            }
        }
    }
}
