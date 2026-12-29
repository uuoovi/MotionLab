// Software renderer for Soft Forms. Outputs 360x336 RGBA, 2x supersampled.
// The surface is a corrugated tube around a deforming 3D trefoil.
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <vector>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

using namespace std;
#ifndef KNOT_SCALE
#define KNOT_SCALE 2
#endif
constexpr int S=KNOT_SCALE, W=360*S, H=336*S, ribs=104, samples=12*ribs, ring=56;
#ifdef KNOT_WIRE
constexpr bool wire=true;
#else
constexpr bool wire=false;
#endif
constexpr double tau=6.283185307179586;

struct V {
    double x,y,z;
    V operator+(V b) const {return {x+b.x,y+b.y,z+b.z};}
    V operator-(V b) const {return {x-b.x,y-b.y,z-b.z};}
    V operator*(double b) const {return {x*b,y*b,z*b};}
    double dot(V b) const {return x*b.x+y*b.y+z*b.z;}
    V cross(V b) const {return {y*b.z-z*b.y,z*b.x-x*b.z,x*b.y-y*b.x};}
    V unit() const {return *this*(1/sqrt(dot(*this)+1e-20));}
    V rx(double t) const {return {x,y*cos(t)-z*sin(t),z*cos(t)+y*sin(t)};}
    V ry(double t) const {return {x*cos(t)-z*sin(t),y,z*cos(t)+x*sin(t)};}
    V rz(double t) const {return {x*cos(t)-y*sin(t),y*cos(t)+x*sin(t),z};}
};

struct Vertex{V p,c; double t,phi;};
struct Pixel{unsigned char r,g,b,a;};
Pixel pixels[H*W];
float depth[H*W];

void raster(Vertex a,Vertex b,Vertex c){
    V e=b.p-a.p,f=c.p-a.p;
    double det=e.x*f.y-e.y*f.x;
    if(abs(det)<1e-8) return;
    int xmin=max(0,(int)ceil(min({a.p.x,b.p.x,c.p.x})));
    int xmax=min(W-1,(int)floor(max({a.p.x,b.p.x,c.p.x})));
    int ymin=max(0,(int)ceil(min({a.p.y,b.p.y,c.p.y})));
    int ymax=min(H-1,(int)floor(max({a.p.y,b.p.y,c.p.y})));
    V col1=b.c-a.c,col2=c.c-a.c;
    // Unwrap the parameter coordinates on triangles that meet the seam.
    if(wire){
        for(auto q:{&b,&c}){
            if(q->t-a.t>samples/2) q->t-=samples;
            if(q->t-a.t<-samples/2) q->t+=samples;
            if(q->phi-a.phi>ring/2) q->phi-=ring;
            if(q->phi-a.phi<-ring/2) q->phi+=ring;
        }
    }
    for(int y=ymin;y<=ymax;y++)for(int x=xmin;x<=xmax;x++){
        double u=((x-a.p.x)*f.y-(y-a.p.y)*f.x)/det;
        if(u < -1e-7 || u > 1.0000001)continue;
        double v=((y-a.p.y)*e.x-(x-a.p.x)*e.y)/det;
        if(v < -1e-7 || u+v > 1.0000001)continue;
        int j=y*W+x;
        float z=a.p.z+u*e.z+v*f.z;
        if(depth[j]>=z)continue;
        depth[j]=z;
        V rgb=a.c+col1*u+col2*v;
        if(wire){
            double along=(a.t+(b.t-a.t)*u+(c.t-a.t)*v)/12;
            double around=(a.phi+(b.phi-a.phi)*u+(c.phi-a.phi)*v)/4;
            double mask=abs(along-round(along))<.054 || abs(around-round(around))<.029;
            double lum=clamp((rgb.x-26.)/220.+rgb.y/340.,0.,1.);
            V outside{18+22*lum,23+27*lum,24+7*lum};
            V stroke{85+113*lum,128+125*lum,53+89*lum};
            rgb=mask ? stroke : outside;
        }
        auto channel=[](double f){return (unsigned char)clamp(f,0.,255.);};
        pixels[j]={channel(rgb.x),channel(rgb.y),channel(rgb.z),255};
    }
}

V center(double t,double u){
    double p=u-.56;
    V a{sin(t)+2*sin(2*t),cos(t)-2*cos(2*t),-sin(3*t)};
    a.x+=.24*sin(3*t+4*p);
    a.y+=.23*sin(t+5*p);
    return a.rx(-.12+.66*sin(p*5.8)).ry(.19+.46*sin(p*8)).rz(.5+3.6*p);
}

void render(double u){
    fill_n(pixels,H*W,Pixel{0,0,0,0});
    fill_n(depth,H*W,-1e8f);
    vector<Vertex> surface(samples*ring);
    V skeleton[64];
    for(int k=0;k<64;k++) skeleton[k]=center(tau*k/64,u);
    const V key=V{-.8,-1,.63}.unit(), view{0,0,1};
    V shine=(key+view).unit();
    V side=V{1,-.2,.28}.unit();
    V corner=V{-.9,.5,.5}.unit();
    V low=V{.15,.93,.28}.unit();
    for(int i=0;i<samples;i++){
        double t=tau*i/samples;
        double ridge=cos(t*ribs), crest=.5+.5*ridge;
        double rad=.52+.12*crest+.044*sin(4*t+4*u);
        V c=center(t,u);
        V axial=(center(t+.001,u)-center(t-.001,u))*500;
        V dir=axial.unit();
        V v1=dir.cross({0,0,1}).unit(),v2=dir.cross(v1);
        for(int j=0;j<ring;j++){
            double phi=tau*j/ring;
            V n=v1*cos(phi)+v2*sin(phi);
            V pos=c+n*rad;
            V N=(n+dir*(.06*ribs*sin(t*ribs)/sqrt(axial.dot(axial)))).unit();
            double obsc=0;
            for(V q:skeleton){
                V w=q-pos;
                double dp=n.dot(w);
                if(dp<=0)continue;
                double r=w.dot(w);
                obsc+=dp/(r*r);
            }
            double ao=1/(1+.36*obsc);
            auto sat=[](double f){return clamp(f,0.,1.);};
            double diff=sat(.36+.42*key.dot(n)+.29*key.dot(N)+.08*pos.z);
            double value=sat((.19+.81*diff)*ao*(.71+.29*crest));
            V rgb{75+185*(1-pow(1-value,2.9)),6+88*value*value,4+29*value};
            double spec=pow(sat(shine.dot(N)),28)+.64*pow(sat(side.dot(N)),26)+
                        .34*pow(sat(corner.dot(N)),28)+.55*pow(sat(low.dot(N)),20);
            double rim=pow(1-sat(n.z),4)*.7*(.48+.52*crest);
            rgb=rgb+(V{88,112,99}*spec+V{75,49,6}*rim)*ao;
            rgb=rgb*(.63+.37*ao);
            double zoom=(39.3+1.6*sin(u*3.7))*S;
            pos=pos*zoom+V{(180.+6*sin(u*4))*S,(165.+6*cos(u*5.))*S,0};
            surface[i*ring+j]={pos,rgb,(double)i,(double)j};
        }
    }
    for(int i=0;i<samples;i++)for(int j=0;j<ring;j++){
        int k=(i+1)%samples,l=(j+1)%ring;
        auto a=surface[i*ring+j], b=surface[i*ring+l], c=surface[k*ring+j], d=surface[k*ring+l];
        raster(a,b,c);raster(b,c,d);
    }
    if(fwrite(pixels,sizeof pixels,1,stdout)!=1) exit(2);
}

int main(int argc,char **argv){
#ifdef _WIN32
    _setmode(_fileno(stdout),_O_BINARY);
#endif
    int first=argc>1?atoi(argv[1]):0, last=argc>2?atoi(argv[2]):first;
    for(int i=first;i<=last;i++)render(i/191.);
    return 0;
}
