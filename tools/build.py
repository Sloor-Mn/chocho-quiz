"""境界データの変換プログラム（使い方は tools/README.md）
python3 tools/build.py <展開したShapefileのフォルダ> <出力フォルダ>
e-Stat「令和2年国勢調査 町丁・字等境界データ」（緯度経度・Shapefile、1都道府県分）を、
都道府県ごとの .bin と index.json に変換する。index.json は該当する都道府県の分だけ更新される。"""
import sys,os,re,json,gzip,zlib,glob,subprocess,tempfile,collections as C,shutil
src,out=sys.argv[1:3]; MS=os.environ.get('MAPSHAPER') or shutil.which('mapshaper') or 'node_modules/.bin/mapshaper'
shp=glob.glob(src+'/r2ka*.shp')[0]; t=tempfile.mkdtemp()
# 「○丁目」「○丁目（分団）」「（その三）」「（うち…）」を町名にまとめる
CH=re.compile(r'(?<=[^一二三四五六七八九十・、，])(?:(?:(?:[一二三四五六七八九十・、，]+|ニ)丁目)+(?:[東西南北]部?|（[^）]*）?)?|（(?:その|うち|[一二三四五六七八九十]+丁目)[^）]*）?)$')
def ms(*a): subprocess.run([MS,*a],check=True,stderr=subprocess.DEVNULL)
base=f'{t}/a.topojson'
# 水面調査区(8154)を除外 → 隣接境界を共有したまま簡略化 → 同名を統合
ms(shp,'encoding=cp932','-filter','HCODE==8101','-simplify','interval=4','keep-shapes','-clean',
   '-each',"k=CITY+'|'+(S_NAME||'')+'|'+CITY_NAME+'|'+PREF_NAME",
   '-o',base,'no-quantization')
def load(field,interval=None):
    p=f'{t}/{field}{interval}.json'
    a=[base]
    if field=='c': a+=['-each',"c=k.split('|')[0]"]
    a+=['-dissolve',field]
    if interval:a+=['-simplify',f'interval={interval}','keep-shapes']
    ms(*a,'-o',p,'format=geojson','precision=0.00001'); return json.load(open(p))['features']
def polys(f):
    g=f['geometry']; return g['coordinates'] if g['type']=='MultiPolygon' else [g['coordinates']]
def enc(rings,o):
    r=[]
    for ring in rings:
        px,py=0,0;d=[]
        for x,y in ring[:-1]:
            X,Y=round((x-o[0])*1e5),round((y-o[1])*1e5); d+=[X-px,Y-py]; px,py=X,Y
        r.append(d)
    return r
def bb(P):
    xs=[c[0] for p in P for c in p[0]];ys=[c[1] for p in P for c in p[0]];return [min(xs),min(ys),max(xs),max(ys)]
fine=load('k'); cities=C.OrderedDict(); pc=os.path.basename(shp)[4:6]
# まとめ先: 「○丁目」などは町名へ。北海道の「北一条西」「北二条西」…は「北一〜二条西」へ(本州の「九条」などは固有の地名なので対象外)
NUM='一二三四五六七八九十〇'; JO=re.compile(f'^(.*?)([{NUM}]+)条(.*)$')
def num(t):
    if '十' in t: a,b=t.split('十',1); return (NUM.index(a)+1 if a else 1)*10+(NUM.index(b)+1 if b else 0)
    return int(''.join('0' if ch=='〇' else str(NUM.index(ch)+1) for ch in t))
keys=[f['properties']['k'].split('|') for f in fine]; to={(c,n):CH.sub('',n) for c,n,_,_ in keys}
if pc=='01':
    g=C.defaultdict(set)
    for (c,_),n in to.items():
        x=JO.match(n)
        if x: g[c,x[1],x[3]].add(x[2])
    for k,n in to.items():
        x=JO.match(n)
        if x and len(g[k[0],x[1],x[3]])>1: v=sorted(g[k[0],x[1],x[3]],key=num); to[k]=f'{x[1]}{v[0]}〜{v[-1]}条{x[3]}'
import csv
with open(f'{t}/m.csv','w',newline='') as fp:
    w=csv.writer(fp); w.writerow(['k','m']); w.writerows(['|'.join(k),'|'.join([k[0],to[k[0],k[1]],k[2],k[3]])] for k in keys)
b2=f'{t}/b.topojson'; ms(base,'-join',f'{t}/m.csv','keys=k,k','string-fields=k,m','-o',b2,'no-quantization'); base=b2
merged=load('m')
chome={(c,v) for (c,n),v in to.items() if v!=n}
for f in fine:
    c,n,cn,pn=f['properties']['k'].split('|'); cities.setdefault(c,dict(name=cn,pref=pn,f=[],m=[],blank=[]))
    P=polys(f); cities[c]['f' if n else 'blank'].append((n,P))
for f in merged:
    c,n,_,_=f['properties']['m'].split('|')
    if (c,n) in chome: cities[c]['m'].append((n,polys(f)))
os.makedirs(out,exist_ok=True); idx=[]; blob=bytearray()
def dump(p,o): json.dump(o,open(p,'w'),ensure_ascii=False,separators=(',',':'))
def pack(o):
    z=gzip.compress(json.dumps(o,ensure_ascii=False,separators=(',',':')).encode(),9,mtime=0); a=len(blob); blob.extend(z); return [a,len(z)]
for c,v in sorted(cities.items()):
    if len(v['f'])<2: print('出題対象外:',v['name'],len(v['f'])); continue
    # 主な範囲: 最大面積のポリゴンから約20km以内でつながる範囲。遠い離島は別扱い
    B=[bb([p]) for _,P in v['f'] for p in P]; B.sort(key=lambda b:-(b[2]-b[0])*(b[3]-b[1])); m=B[0][:];ch=True;G=.2
    while ch:
        ch=False
        for b in B:
            if b[0]<m[2]+G and b[2]>m[0]-G and b[1]<m[3]+G and b[3]>m[1]-G:
                n=[min(m[0],b[0]),min(m[1],b[1]),max(m[2],b[2]),max(m[3],b[3])]
                if n!=m: m=n;ch=True
    o=[round(m[0],5),round(m[1],5)]
    E=lambda L:[dict(n=n,p=enc([r for p in P for r in p],o)) for n,P in L]
    at=pack(dict(o=o,main=[round(x,5) for x in m],f=[dict(x,g=1) if (c,to[c,x['n']]) in chome else x for x in E(v['f'])],m=E(v['m']),b=E(v['blank'])))
    nm=len({to[c,n] for n,_ in v['f']})
    az=lambda L:len({re.sub('^(?:大字|字)(?=.)','',n) for n in L})
    idx.append([c,v['name'],len(v['f']),nm,*at,az([n for n,_ in v['f']]),az({to[c,n] for n,_ in v['f']})])
land=load('c',40)
at=pack([dict(c=f['properties']['c'],p=enc([p[0] for p in polys(f)],[0,0])) for f in land])
open(f'{out}/{pc}.bin','wb').write(blob)
ip=f'{out}/index.json'; I=json.load(open(ip)) if os.path.exists(ip) else []
I=[x for x in I if x['code']!=pc]+[dict(code=pc,name=next(iter(cities.values()))['pref'],size=len(blob),v=format(zlib.crc32(bytes(blob)),'x'),land=at,cities=idx)]
dump(ip,sorted(I,key=lambda x:x['code'])); print(len(idx),'市町村',sum(x[2] for x in idx),'地名 / まとめ',sum(x[3] for x in idx)); print(idx[:3])
