#!/usr/bin/env python3
"""Render a self-contained, animated GitHub profile. Python 3.12 + fonttools + pillow.

GITHUB_TOKEN: public GraphQL reads; STATIC=1: final animation frame.
--offline: use the checked-in public snapshot; --sample: explicit labelled demo.
No token, SVG script, external font, or active content is written to the cards.
"""
from __future__ import annotations
import argparse, base64, copy, datetime as dt, hashlib, html, io, json, logging
import math, os, random, re, sys, urllib.error, urllib.request
from collections import Counter, defaultdict
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree as ET
from fontTools import subset
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw

logging.getLogger('fontTools').setLevel(logging.ERROR)
ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / 'profile'
CARDS = PROFILE / 'cards'
STATIC = os.environ.get('STATIC') == '1'
TODAY = dt.datetime.now(dt.timezone.utc).date()
BG, BORDER, TEXT, MUTED = '#0F1012', '#26292E', '#F3EEE6', '#A29C94'
ORANGE, BUTTER, SAGE, BLUSH = '#FF8A3D', '#FFD45C', '#8FD694', '#FF9EB1'
ACCENTS = [ORANGE, BLUSH, SAGE, BUTTER]
HEAT = ['#1C1E22', '#2E4429', '#4C7A38', SAGE, BUTTER, ORANGE]
CFG = json.loads((PROFILE / 'config.json').read_text())
ICONS = json.loads((PROFILE / 'icons.json').read_text())['icons']
FONT_FILES = {'b500': 'bricolage-grotesque-500.woff', 'b700': 'bricolage-grotesque-700.woff',
              'b800': 'bricolage-grotesque-800.woff', 'm400': 'fragment-mono-400.woff'}
FONTS = {k: TTFont(PROFILE / 'fonts' / v) for k, v in FONT_FILES.items()}

def esc(value): return html.escape(str(value), quote=True)
def num(value): return 'n/a' if value is None else f'{value:,}'
def fmt(n): return f'{n / 1000:.1f}k' if n >= 1000 else str(n)
def f(n): return f'{n:.2f}'.rstrip('0').rstrip('.')
def width(s, size=20, face='b500'):
    font = FONTS[face]; cmap = font.getBestCmap(); metrics = font['hmtx'].metrics
    return sum(metrics.get(cmap.get(ord(c), '.notdef'), (0, 0))[0] for c in str(s)) * size / font['head'].unitsPerEm

def fit(s, max_width, size=20, face='b500'):
    if width(s,size,face) <= max_width: return str(s)
    s = str(s)
    while s and width(s+'...',size,face) > max_width: s = s[:-1]
    return s.rstrip()+'...'

def wrap(s, max_width, size=20, face='b500', limit=3):
    lines=[]; line=''
    for word in str(s).split():
        trial=(line+' '+word).strip()
        if line and width(trial,size,face)>max_width:
            lines.append(line); line=word
        else: line=trial
    if line: lines.append(line)
    if len(lines)>limit: lines=lines[:limit-1]+[fit(' '.join(lines[limit-1:]),max_width,size,face)]
    return lines

def get(url, token=None, payload=None):
    headers={'User-Agent':'shashank-profile-cards/1.0','Accept':'application/vnd.github+json' if 'api.github.com' in url else '*/*'}
    if token: headers['Authorization']='Bearer '+token
    if payload is not None: headers['Content-Type']='application/json'
    req=urllib.request.Request(url,headers=headers,data=json.dumps(payload).encode() if payload is not None else None)
    with urllib.request.urlopen(req,timeout=25) as r: return r.read()

def graphql(query, variables, token):
    result=json.loads(get('https://api.github.com/graphql',token,{'query':query,'variables':variables}))
    if result.get('errors'): raise RuntimeError('; '.join(x['message'] for x in result['errors']))
    if not result.get('data',{}).get('user'): raise RuntimeError('GitHub user not found')
    return result['data']['user']

class PublicCalendar(HTMLParser):
    def __init__(self): super().__init__(); self.days={}; self.tip=None
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if a.get('data-date') and 'ContributionCalendar-day' in a.get('class',''):
            self.days[a['id']]={'date':a['data-date'],'count':0,'level':int(a.get('data-level',0))}
        if tag=='tool-tip': self.tip=a.get('for')
    def handle_endtag(self,tag):
        if tag=='tool-tip': self.tip=None
    def handle_data(self,text):
        if self.tip in self.days:
            m=re.search(r'([\d,]+) contribution',text)
            if m: self.days[self.tip]['count']=int(m[1].replace(',',''))

class AchievementParser(HTMLParser):
    """Parse public achievement images only; never infer an earned badge."""
    def __init__(self): super().__init__(); self.items={}
    def handle_starttag(self,tag,attrs):
        a=dict(attrs); src=a.get('src',''); alt=a.get('alt','')
        if tag=='img' and '/achievements/' in src and alt:
            match=re.search(r'/achievements/([^/]+)/',src)
            title=re.sub(r'^Achievement:\s*','',alt).strip()
            tier=re.search(r'(?:x|tier[-_]?)(\d+)',src+' '+title,re.I)
            if title and match:
                self.items[match[1]]={'name':re.sub(r'\s*x\d+$','',title),'tier':int(tier[1]) if tier else 1}

def fetch_data(offline=False, sample=False):
    path=CARDS/'data.json'
    cached=json.loads(path.read_text()) if path.exists() else {}
    if cached.get('username')!=CFG['username']: cached={}
    if sample:
        rng=random.Random(42)
        days=[{'date':(TODAY-dt.timedelta(days=364-i)).isoformat(),'count':rng.choice([0,0,1,2,3,5,8,13]),'level':0} for i in range(365)]
        return {'username':CFG['username'],'followers':42,'repositories':16,'stars':128,'commits':312,'prs':28,'issues':17,'contributed_to':9,'created_at':'2023-01-01T00:00:00Z','contributions':sum(d['count'] for d in days),'days':days,'languages':{'Python':54000,'TypeScript':36000,'JavaScript':24000,'HTML':8000},'achievements':[],'achievements_status':'sample','updated':TODAY.isoformat(),'source':'SAMPLE DATA - NOT ACCOUNT METRICS','sample':True}
    if offline:
        if not cached: raise RuntimeError('No cached data. Run online or explicitly use --sample.')
        return cached
    token=os.environ.get('GITHUB_TOKEN'); u=CFG['username']; data=copy.deepcopy(cached)
    errors=[]
    if token:
        previous=copy.deepcopy(data)
        try:
            basic=graphql('''query($login:String!){user(login:$login){name login createdAt followers{totalCount} repositories(ownerAffiliations:OWNER,privacy:PUBLIC,isFork:false){totalCount} pullRequests{totalCount} issues{totalCount} repositoriesContributedTo(contributionTypes:[COMMIT,ISSUE,PULL_REQUEST,REPOSITORY]){totalCount}}}''',{'login':u},token)
            data.update(username=u,name=basic['name'],created_at=basic['createdAt'],followers=basic['followers']['totalCount'],repositories=basic['repositories']['totalCount'],prs=basic['pullRequests']['totalCount'],issues=basic['issues']['totalCount'],contributed_to=basic['repositoriesContributedTo']['totalCount'],source='GitHub GraphQL API',sample=False,updated=TODAY.isoformat())
            start=TODAY-dt.timedelta(days=364); by_date={}; commits=0
            # Small windows avoid GitHub's contribution query resource limits.
            while start<=TODAY:
                end=min(start+dt.timedelta(days=89),TODAY)
                block=graphql('''query($login:String!,$from:DateTime!,$to:DateTime!){user(login:$login){contributionsCollection(from:$from,to:$to){totalCommitContributions contributionCalendar{weeks{contributionDays{date contributionCount}}}}}}''',{'login':u,'from':start.isoformat()+'T00:00:00Z','to':end.isoformat()+'T23:59:59Z'},token)['contributionsCollection']
                commits+=block['totalCommitContributions']
                for w in block['contributionCalendar']['weeks']:
                    for d in w['contributionDays']:
                        if TODAY-dt.timedelta(days=364)<=dt.date.fromisoformat(d['date'])<=TODAY:
                            by_date[d['date']]={'date':d['date'],'count':d['contributionCount']}
                start=end+dt.timedelta(days=1)
            data.update(days=sorted(by_date.values(),key=lambda d:d['date']),commits=commits,calendar_source='GitHub GraphQL API')
            data['contributions']=sum(d['count'] for d in data['days'])
            langs=Counter(); stars=0; repos=[]; cursor=None
            while True:
                page=graphql('''query($login:String!,$cursor:String){user(login:$login){repositories(first:100,after:$cursor,ownerAffiliations:OWNER,privacy:PUBLIC,isFork:false){pageInfo{hasNextPage endCursor} nodes{name url description stargazerCount primaryLanguage{name} languages(first:100){edges{size node{name}}}}}}}''',{'login':u,'cursor':cursor},token)['repositories']
                for r in page['nodes']:
                    stars+=r['stargazerCount']; repos.append({'name':r['name'],'url':r['url'],'description':r['description'],'language':(r['primaryLanguage'] or {}).get('name'),'stars':r['stargazerCount']})
                    for e in r['languages']['edges']: langs[e['node']['name']]+=e['size']
                if not page['pageInfo']['hasNextPage']: break
                cursor=page['pageInfo']['endCursor']
            data.update(stars=stars,languages=dict(langs),repos=repos)
        except Exception as exc:
            data=previous
            errors.append('GraphQL: '+str(exc))
    # Public REST/calendar bootstraps fresh accounts without a local token.
    if not data.get('days') or (not token and data.get('updated')!=TODAY.isoformat()):
        try:
            user=json.loads(get('https://api.github.com/users/'+u)); repos=[]; page=1
            while True:
                batch=json.loads(get(f'https://api.github.com/users/{u}/repos?per_page=100&page={page}'))
                repos+=batch
                if len(batch)<100: break
                page+=1
            repos=[r for r in repos if not r['fork']]; langs=Counter()
            for r in repos:
                for name,size in json.loads(get(r['languages_url'])).items(): langs[name]+=size
            cal=PublicCalendar();cal.feed(get(f'https://github.com/users/{u}/contributions').decode())
            if not cal.days: raise RuntimeError('Public calendar markup unavailable')
            days=sorted(cal.days.values(),key=lambda d:d['date'])
            data.update(username=u,name=user.get('name'),followers=user['followers'],repositories=len(repos),stars=sum(r['stargazers_count'] for r in repos),created_at=user['created_at'],languages=dict(langs),days=days,contributions=sum(d['count'] for d in days),source='public GitHub snapshot',calendar_source='public GitHub contribution calendar',sample=False,updated=TODAY.isoformat())
            for key in ['commits','prs','issues','contributed_to']: data.setdefault(key,None)
        except Exception as exc: errors.append('Public fallback: '+str(exc))
    if not data.get('days'):
        print('No GitHub data available; rendering CLEARLY LABELLED SAMPLE DATA.',file=sys.stderr)
        return fetch_data(sample=True)
    try:
        parser=AchievementParser()
        parser.feed(get(f'https://github.com/{u}?tab=achievements').decode())
        data['achievements']=list(parser.items.values()); data['achievements_status']='verified' if parser.items else 'none visible'
    except Exception:
        data.setdefault('achievements',[]); data['achievements_status']='unavailable'
    try:
        avatar=get(f'https://avatars.githubusercontent.com/{u}?s=512')
        image=Image.open(io.BytesIO(avatar)).convert('RGB');buf=io.BytesIO();image.resize((360,360)).save(buf,format='PNG')
        (CARDS/'avatar.png').write_bytes(buf.getvalue())
    except Exception as exc: print('Avatar: using bundled cached photo.',file=sys.stderr)
    if errors: print('Using last verified fields where needed: '+' | '.join(errors),file=sys.stderr)
    path.write_text(json.dumps(data,indent=2,ensure_ascii=False)+'\n')
    return data

CSS = '''
text{font-kerning:none;text-rendering:geometricPrecision} .f500{font-family:Bricolage;font-weight:500}.f700{font-family:Bricolage;font-weight:700}.f800{font-family:Bricolage;font-weight:800}.mono{font-family:Fragment;font-weight:400}
@keyframes spin{to{transform:rotate(360deg)}} @keyframes flip{0%,35%,100%{transform:scaleX(1)}50%{transform:scaleX(.04)}65%{transform:scaleX(1)}}
@keyframes float{0%,100%{transform:translateY(0)}50%{transform:translateY(-7px)}} @keyframes grow{0%,6%{transform:scaleY(0)}35%,95%,100%{transform:scaleY(1)}}
@keyframes pop{0%,15%{opacity:0;transform:translateY(12px)}35%,100%{opacity:1;transform:translateY(0)}} @keyframes pulse{0%,100%{opacity:.45}50%{opacity:1}}
@keyframes assemble{0%,4%{transform:translate(var(--dx),var(--dy)) rotate(var(--r));opacity:0}16%,65%{transform:translate(0,0) rotate(0);opacity:1}78%,90%{transform:translate(var(--dx),var(--dy)) rotate(var(--r));opacity:0}100%{transform:translate(var(--dx),var(--dy)) rotate(var(--r));opacity:0}}
@keyframes photo{0%,19%{opacity:0}28%,64%{opacity:1}74%,100%{opacity:0}}
@keyframes bubble{0%,6%{opacity:0;transform:translateY(12px)}10%,91%{opacity:1;transform:translateY(0)}96%,100%{opacity:0}}
@keyframes typing{0%,15%,100%{opacity:0}4%,10%{opacity:1}} @keyframes dot{0%,100%{transform:translateY(0)}50%{transform:translateY(-5px)}}
@keyframes fall{0%{opacity:0;transform:translateY(-170px) scale(.8)}7%{opacity:1;transform:translateY(3px) scale(1)}9%,72%{opacity:1;transform:translateY(0) scale(1)}82%,100%{opacity:0;transform:translateY(0) scale(1.28)}}
@keyframes sweep{0%,15%{transform:translateX(-1400px)}65%,100%{transform:translateX(1400px)}} @keyframes slice{0%,9%{transform:translateY(-65px);opacity:0}35%,100%{transform:translateY(0);opacity:1}}
@keyframes underline{0%,100%{opacity:.25;transform:scaleX(.65)}50%{opacity:1;transform:scaleX(1)}}
.spin{animation:spin 26s linear infinite;transform-box:fill-box;transform-origin:center}.flip{animation:flip 6s ease-in-out infinite;transform-box:fill-box;transform-origin:center}.float{animation:float 5s ease-in-out infinite}.pulse{animation:pulse 2.5s ease-in-out infinite}.sweep{animation:sweep 9s ease-in-out infinite}.reduced-only{display:none}
@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important}.animated-only{display:none}.reduced-only{display:inline}.photo{opacity:1!important}.tile{display:none}}
'''

class SVG:
    def __init__(self,name,height,width_=1280,title='',subtitle='',accent=ORANGE):
        self.name=name; self.w=width_; self.h=height; self.parts=[]; self.defs=[]; self.rules=[]; self.chars=defaultdict(set); self.accent=accent
        self.parts.append(f'<rect x="1" y="1" width="{width_-2}" height="{height-2}" rx="18" fill="{BG}" stroke="{BORDER}" stroke-width="2"/>')
        if title:
            self.text(40,44,title,13,'m400',accent)
            if subtitle: self.text(40,82,subtitle,30,'b800')
    def add(self,s): self.parts.append(s)
    def rect(self,x,y,w,h,fill=BORDER,rx=0,extra=''):
        self.add(f'<rect x="{f(x)}" y="{f(y)}" width="{f(max(0,w))}" height="{f(max(0,h))}" rx="{rx}" fill="{fill}" {extra}/>')
    def circle(self,x,y,r,fill,extra=''):
        self.add(f'<circle cx="{f(x)}" cy="{f(y)}" r="{f(r)}" fill="{fill}" {extra}/>')
    def line(self,x1,y1,x2,y2,color=BORDER,extra=''):
        self.add(f'<path d="M{f(x1)} {f(y1)}L{f(x2)} {f(y2)}" fill="none" stroke="{color}" {extra}/>')
    def text(self,x,y,value,size=20,face='b500',color=TEXT,anchor='start',extra=''):
        value=str(value);self.chars[face].update(value)
        cls='mono' if face=='m400' else 'f'+face[1:]
        self.add(f'<text data-check="text" x="{f(x)}" y="{f(y)}" fill="{color}" font-size="{size}" text-anchor="{anchor}" class="{cls}" {extra}>{esc(value)}</text>')
    def lines(self,x,y,value,max_width,size=20,face='b500',color=TEXT,limit=3,leading=1.35):
        for i,line in enumerate(wrap(value,max_width,size,face,limit)):self.text(x,y+i*size*leading,line,size,face,color)
    def pill(self,x,y,label,color=MUTED,fill='#1C1E22',size=12):
        w=width(label,size,'m400')+24;self.rect(x,y,w,25,fill,12);self.text(x+12,y+17,label,size,'m400',color);return w
    def logo(self,name,x,y,size=26,color=None,extra=''):
        item=ICONS.get(name)
        if not item:
            self.text(x+size/2,y+size*.7,name[:2].upper(),size*.48,'b800',color or MUTED,'middle');return
        color=color or '#'+item['hex']
        self.add(f'<g transform="translate({f(x)} {f(y)}) scale({f(size/24)})" {extra}><path d="{esc(item["path"])}" fill="{color}"/></g>')
    def status(self,data,y=None):
        label='SAMPLE DATA / NOT YOUR METRICS' if data.get('sample') else 'PUBLIC DATA / '+data.get('updated','unknown')
        self.text(self.w-34,y or self.h-22,label,10,'m400',MUTED,'end')
    def write(self):
        font_css=[]
        for face,chars in self.chars.items():
            font=TTFont(PROFILE/'fonts'/FONT_FILES[face]);opts=subset.Options();opts.flavor='woff';opts.recalc_timestamp=False
            sub=subset.Subsetter(options=opts);sub.populate(text=''.join(sorted(chars)));sub.subset(font);font.flavor='woff'
            buf=io.BytesIO();font.save(buf);enc=base64.b64encode(buf.getvalue()).decode()
            family='Fragment' if face=='m400' else 'Bricolage';weight=400 if face=='m400' else int(face[1:])
            font_css.append(f'@font-face{{font-family:{family};font-weight:{weight};src:url(data:font/woff;base64,{enc}) format("woff")}}')
        body=''.join(self.parts);defs=''.join(self.defs)
        # SMIL has no media-query switch. Supply an animation-free duplicate for
        # reduced motion, renaming every ID/reference to keep XML IDs unique.
        def strip_smil(value):return re.sub(r'<(?:animate|animateTransform|animateMotion)\b[^>]*(?:/>|>.*?</(?:animate|animateTransform|animateMotion)>)','',value,flags=re.S)
        clean=strip_smil(body);clean_defs=strip_smil(defs)
        clean=re.sub(r'\sclass="([^"]*)"',lambda m:' class="'+m[1].replace('photo','photo static-photo')+'"',clean)
        if STATIC:
            body=clean;defs=clean_defs
        elif clean!=body or clean_defs!=defs:
            combined=clean_defs+clean
            for ident in re.findall(r'\bid="([^"]+)"',combined):
                for source in ['id="'+ident+'"','url(#'+ident+')','href="#'+ident+'"']:
                    target=source.replace(ident,'rm-'+ident)
                    clean=clean.replace(source,target);clean_defs=clean_defs.replace(source,target)
            defs+=clean_defs
            body='<g class="animated-only">'+body+'</g><g class="reduced-only">'+clean+'</g>'
        style=''.join(font_css)+CSS+''.join(self.rules)
        if STATIC: style+='*{animation:none!important}.photo{opacity:1!important}.tile{display:none}'
        xml=f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}" role="img" aria-labelledby="title desc"><title id="title">{esc(self.name.replace("-"," "))} / {esc(CFG["name"])}</title><desc id="desc">Animated profile card. Essential information remains visible with reduced motion.</desc><defs>{defs}</defs><style>{style}</style>{body}</svg>'
        ET.fromstring(xml)
        (CARDS/(self.name+'.svg')).write_text(xml)

def image_uri():
    path=CARDS/'avatar.png'
    if not path.exists(): path=PROFILE/'avatar.png'
    if path.exists(): return 'data:image/png;base64,'+base64.b64encode(path.read_bytes()).decode()
    image=Image.new('RGB',(360,360),BG);d=ImageDraw.Draw(image);d.ellipse((30,30,330,330),fill=ORANGE);buf=io.BytesIO();image.save(buf,format='PNG')
    return 'data:image/png;base64,'+base64.b64encode(buf.getvalue()).decode()

def calendar(data):
    today=dt.date.fromisoformat(data.get('updated',TODAY.isoformat())); start=today-dt.timedelta(days=364)
    start-=dt.timedelta(days=(start.weekday()+1)%7)
    by_date={d['date']:d['count'] for d in data['days']}
    return [(start+dt.timedelta(days=i),by_date.get((start+dt.timedelta(days=i)).isoformat(),0)) for i in range(371)],today

def heat(n,max_=10):
    if n==0:return HEAT[0]
    return HEAT[min(5,1+int(4*math.log1p(n)/max(1,math.log1p(max_))))]

def header(data):
    s=SVG('01-header',530);cx,cy=236,242
    s.defs += ['<linearGradient id="ring" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#FF8A3D"/><stop offset=".5" stop-color="#FFD45C"/><stop offset="1" stop-color="#8FD694"/></linearGradient>',f'<clipPath id="avatar-clip"><circle cx="{cx}" cy="{cy}" r="112"/></clipPath>']
    s.circle(cx,cy,177,'none',extra=f'stroke="{BORDER}" stroke-dasharray="3 8"')
    for i,name in enumerate(['Python','React','Next.js','Node.js','TensorFlow','PyTorch','GitHub','TypeScript']):
        a=i*math.tau/8;px=cx+177*math.cos(a);py=cy+177*math.sin(a)
        s.add(f'<g><animateTransform attributeName="transform" type="rotate" from="0 {cx} {cy}" to="360 {cx} {cy}" dur="56s" repeatCount="indefinite"/>')
        s.circle(px,py,21,BG,extra=f'stroke="{BORDER}"');s.logo(name,px-11,py-11,22,color=ACCENTS[i%4]);s.add('</g>')
    days,today=calendar(data);week_counts=[sum(n for _,n in days[i:i+7]) for i in range(0,364,7)];max_=max(week_counts or [1])
    for i,n in enumerate(week_counts):
        a=-math.pi/2+i*math.tau/52;r=139;length=9+12*n/max(1,max_)
        s.line(cx+r*math.cos(a),cy+r*math.sin(a),cx+(r+length)*math.cos(a),cy+(r+length)*math.sin(a),heat(n,max_),extra='stroke-width="4" stroke-linecap="round"')
    s.circle(cx,cy,123,'none',extra='stroke="url(#ring)" stroke-width="5" stroke-dasharray="330 24 170 32" class="spin"')
    uri=image_uri();img=Image.open(io.BytesIO(base64.b64decode(uri.split(',')[1]))).convert('RGB').resize((22,22))
    rng=random.Random(18);s.add('<g clip-path="url(#avatar-clip)">')
    for yy in range(22):
        for xx in range(22):
            x=cx-112+xx*224/22;y=cy-112+yy*224/22
            if (x+5-cx)**2+(y+5-cy)**2>115**2:continue
            r,g,b=img.getpixel((xx,yy));dx=rng.randint(-170,170);dy=rng.randint(-160,160);rr=rng.randint(-150,150)
            s.rect(x,y,10.7,10.7,f'#{r:02x}{g:02x}{b:02x}',1,extra=f'class="tile" style="--dx:{dx}px;--dy:{dy}px;--r:{rr}deg;animation:assemble 14s ease-in-out infinite;animation-delay:{rng.random()*.3:.2f}s;transform-box:fill-box;transform-origin:center"')
    s.add(f'<image href="{uri}" x="{cx-112}" y="{cy-112}" width="224" height="224" class="photo" style="animation:photo 14s ease-in-out infinite"/>')
    s.rect(cx-150,cy-30,300,12,'#FFFFFF',extra='opacity=".12" class="sweep" transform="rotate(-25 236 242)"');s.add('</g>')
    s.rect(160,384,112,25,'#1C1E22',12)
    s.circle(173,397,3.5,SAGE,extra='class="pulse"');s.text(185,402,'BUILDING',12,'m400',SAGE)
    s.text(455,80,'~/github $ whoami',16,'m400',ORANGE)
    name_size=min(70,720/max(1,width(CFG['name'],1,'b800')))
    s.text(450,167,CFG['name'],name_size,'b800')
    roles=CFG['roles'][:4];s.rect(453,197,742,54,'#191B1F',11)
    for i,role in enumerate(roles):
        s.add(f'<g opacity="{1 if i==0 else 0}">')
        vals=';'.join('1' if j==i else '0' for j in range(5))
        if i==0: vals='1;0;0;0;1'
        s.add(f'<animate attributeName="opacity" values="{vals}" calcMode="discrete" dur="16s" repeatCount="indefinite"/>')
        s.add(f'<clipPath id="role-{i}"><rect x="473" y="208" width="680" height="35"><animate attributeName="width" values="0;680;680;0" keyTimes="0;.20;.82;1" dur="4s" repeatCount="indefinite"/></rect></clipPath>')
        s.text(473,232,role,23,'m400',TEXT,extra=f'clip-path="url(#role-{i})"');s.add('</g>')
    s.rect(1166,211,11,27,ORANGE,extra='class="pulse"')
    # Small drawn location, education and learning icons.
    for y,label,kind in [(289,CFG['location'],'pin'),(327,CFG['college'],'school'),(361,CFG['degree']+' / '+CFG['years'],'school'),(399,CFG['learning'],'code')]:
        if kind=='pin': s.add(f'<path d="M466 {y-18}c-8 0-12 5-12 11 0 8 12 16 12 16s12-8 12-16c0-6-4-11-12-11Z" fill="none" stroke="{ORANGE}" stroke-width="1.6"/><circle cx="466" cy="{y-7}" r="3" fill="{ORANGE}"/>')
        elif kind=='school':s.add(f'<path d="m454 {y-10} 12-7 12 7-12 7-12-7m5 3v9h14v-9" fill="none" stroke="{SAGE}" stroke-width="1.5"/>')
        else:s.add(f'<path d="m460 {y-16}-7 7 7 7m12-14 7 7-7 7m-4-16-4 18" fill="none" stroke="{BUTTER}" stroke-width="1.5"/>')
        s.text(493,y,fit(label,680,17,'b500'),17,'b500',MUTED)
    stats=[('FOLLOWERS',data.get('followers')),('STARS',data.get('stars')),('PUBLIC REPOS',data.get('repositories')),('YEARLY ACTIVITY',data.get('contributions'))]
    for i,(label,value) in enumerate(stats):
        x=455+i*183;s.text(x,458,num(value),28,'b800',ACCENTS[i]);s.text(x,481,label,10,'m400',MUTED)
    s.status(data);s.write()

def about(data):
    s=SVG('02-about',580,title='01 / A LITTLE ABOUT ME',subtitle='Meet the person behind the commits.',accent=SAGE)
    s.line(40,111,1240,111)
    s.add(f'<defs><clipPath id="mini"><circle cx="65" cy="150" r="23"/></clipPath></defs><image href="{image_uri()}" x="42" y="127" width="46" height="46" clip-path="url(#mini)"/>')
    s.circle(83,166,5,SAGE,extra=f'stroke="{BG}" stroke-width="2"');s.text(102,147,CFG['name'],18,'b700');s.text(102,168,'online / usually replies in a commit',12,'m400',SAGE)
    for row,(q,a) in enumerate(CFG['about']):
        y=196+row*86
        for side,value in enumerate([q,a]):
            w=min(690,width(value,20,'b500')+42);x=44 if not side else 1236-w;yy=y+(33 if side else 0);delay=row*2.5+side*.85
            # Each bubble has its own typing prelude, followed by a stable hold.
            s.add(f'<g style="animation:typing 22s linear infinite;animation-delay:{delay:.2f}s;opacity:0">');s.rect(x,yy,w if w<110 else 80,34,'#22252A',16)
            for k in range(3):s.circle(x+24+k*13,yy+17,3.1,MUTED,extra=f'style="animation:dot .65s ease-in-out {k*.12}s infinite"')
            s.add('</g>')
            s.add(f'<g style="animation:bubble 22s ease-in-out infinite;animation-delay:{delay:.2f}s">');s.rect(x,yy,w,38,ORANGE if side else '#22252A',16)
            s.text(x+20,yy+26,value,20,'b500',BG if side else TEXT);s.add('</g>')
    s.write()

def stack(data):
    s=SVG('03-tech-stack',488,title='02 / THE TOOLBOX',subtitle='From interface to intelligence.',accent=BUTTER)
    s.text(1240,44,'36 TOOLS / THREE ORBITS',12,'m400',MUTED,'end')
    s.defs += ['<radialGradient id="ball" cx=".32" cy=".18" r=".82"><stop stop-color="#FFFFFF"/><stop offset=".44" stop-color="#F4EDE0"/><stop offset=".82" stop-color="#C7BDAD"/><stop offset="1" stop-color="#8C8376"/></radialGradient>', '<filter id="shadow" x="-60%" y="-60%" width="220%" height="240%"><feDropShadow dx="0" dy="9" stdDeviation="5" flood-opacity=".45"/></filter>']
    for ri,ring in enumerate(CFG['stack_rings']):
        cx=225+ri*415;cy=286;rx=157;ry=81;duration=32+ri*5;direction=1 if ri%2==0 else -1
        s.text(cx,142,ring['title'],12,'m400',ACCENTS[(ri+2)%4],'middle')
        s.add(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="none" stroke="{BORDER}" stroke-width="2" transform="rotate(-13 {cx} {cy})"/>')
        # Every ball follows sampled elliptical positions with SMIL translate,
        # scale and opacity. Front and back copies use complementary clipping.
        s.defs.append(f'<clipPath id="back-{ri}"><rect x="{cx-rx-60}" y="{cy-ry-70}" width="{2*rx+120}" height="{ry+70}"/></clipPath><clipPath id="front-{ri}"><rect x="{cx-rx-60}" y="{cy}" width="{2*rx+120}" height="{ry+90}"/></clipPath>')
        for half in ['back','front']:
            s.add(f'<g clip-path="url(#{half}-{ri})">')
            for j,name in enumerate(ring['tools']):
                samples=[];scales=[];opac=[]
                for k in range(49):
                    a=j*math.tau/12+direction*k*math.tau/48
                    xx=rx*math.cos(a);yy=ry*math.sin(a)
                    # Rotate ellipse in screen space, preserving upright logos.
                    xx,yy=xx*.974-yy*(-.225),xx*(-.225)+yy*.974
                    samples.append(f'{cx+xx:.2f} {cy+yy:.2f}');scales.append(f'{.77+.24*math.sin(a):.3f}');opac.append(f'{.69+.31*(math.sin(a)+1)/2:.3f}')
                x,y=map(float,samples[0].split());base=scales[0]
                s.add(f'<g transform="translate({x} {y})"><animateTransform attributeName="transform" type="translate" values="{";".join(samples)}" dur="{duration}s" repeatCount="indefinite"/><g transform="scale({base})" opacity="{opac[0]}"><animateTransform attributeName="transform" type="scale" values="{";".join(scales)}" dur="{duration}s" repeatCount="indefinite"/><animate attributeName="opacity" values="{";".join(opac)}" dur="{duration}s" repeatCount="indefinite"/>')
                s.circle(0,0,29,'url(#ball)',extra='filter="url(#shadow)" stroke="#E8DECF" stroke-width="1"')
                s.add('<ellipse cx="-8" cy="-17" rx="11" ry="4" fill="white" opacity=".5" transform="rotate(-20)"/>')
                color='#'+ICONS.get(name,{}).get('hex','222222')
                rgb=tuple(int(color[i:i+2],16) for i in [1,3,5])
                if sum(rgb)>570:color='#5C4A24'
                s.logo(name,-13,-13,26,color=color);s.add(f'<title>{esc(name)}</title></g></g>')
            s.add('</g>')
        s.text(cx,425,['FRONTEND / LANGUAGES','APIs / DATA / DELIVERY','MODELS / PIPELINES'][ri],11,'m400',MUTED,'middle')
    s.write()

def profile_rank(data):
    score=(data.get('commits') or 0)+(data.get('stars') or 0)*8+(data.get('prs') or 0)*4+(data.get('followers') or 0)*3
    return next((rank for threshold,rank in [(10000,'S'),(5000,'A+'),(2000,'A'),(800,'A-'),(200,'B+') ] if score>=threshold),'B')

def stats(data):
    s=SVG('04-stats',432,630,title='03 / GITHUB STATS',subtitle='A little momentum.',accent=ORANGE)
    s.defs+=['<linearGradient id="gold"><stop stop-color="#9D6523"/><stop offset=".25" stop-color="#FFECA0"/><stop offset=".55" stop-color="#FFD45C"/><stop offset="1" stop-color="#AF7028"/></linearGradient>']
    s.add('<g class="flip">');s.circle(503,189,61,'#8D5C20');s.circle(498,182,61,'url(#gold)',extra='stroke="#FFF1AF" stroke-width="2"');s.circle(498,182,50,'none',extra='stroke="#8F6425" stroke-width="1" stroke-dasharray="2 5"')
    s.text(498,198,profile_rank(data),47,'b800','#614516','middle');s.text(498,266,'PROFILE RANK',10,'m400',MUTED,'middle');s.text(498,281,'custom formula',9,'m400',MUTED,'middle');s.add('</g>')
    values=[('COMMITS',data.get('commits'),ORANGE),('PRs',data.get('prs'),SAGE),('ISSUES',data.get('issues'),BLUSH),('STARS',data.get('stars'),BUTTER)]
    s.add(f'<path d="M42 328l56 24h299l-53-24Z" fill="#17191D" stroke="{BORDER}"/>')
    maxlog=max([math.log1p(v or 0) for _,v,_ in values]+[1])
    for i,(label,value,color) in enumerate(values):
        x=63+i*85;y=323;h=18+140*math.log1p(value or 0)/maxlog
        s.add(f'<g style="transform-origin:{x}px {y}px;animation:grow 5s ease-in-out infinite;animation-delay:{i*.12}s">')
        s.rect(x,y-h,39,h,color,2)
        s.add(f'<path d="M{x+39} {y-h}l15-10v{h}l-15 10Z" fill="{color}" opacity=".5"/><path d="M{x} {y-h}l15-10h39l-15 10Z" fill="{color}" opacity=".8"/>');s.add('</g>')
        s.text(x+25,y-h-22,num(value),23,'b800',TEXT,'middle',extra=f'style="animation:pop 5s ease-out infinite;animation-delay:{i*.12}s"')
        s.text(x+23,373,label,10,'m400',MUTED,'middle')
    s.text(40,404,'Commits: last year / other metrics: all time',10,'m400',MUTED)
    s.write()

def arc_point(cx,cy,rx,ry,a): return cx+rx*math.cos(a),cy+ry*math.sin(a)
def donut_path(cx,cy,rx,ry,irx,iry,a,b,offset=0):
    p1=arc_point(cx,cy,rx,ry,a);p2=arc_point(cx,cy,rx,ry,b);q2=arc_point(cx,cy,irx,iry,b);q1=arc_point(cx,cy,irx,iry,a);large=int(b-a>math.pi)
    return f'M{f(p1[0])} {f(p1[1]+offset)} A{rx} {ry} 0 {large} 1 {f(p2[0])} {f(p2[1]+offset)} L{f(q2[0])} {f(q2[1]+offset)} A{irx} {iry} 0 {large} 0 {f(q1[0])} {f(q1[1]+offset)}Z'

def languages(data):
    s=SVG('05-languages',432,630,title='04 / MOST USED LANGUAGES',subtitle='The code, by bytes.',accent=SAGE)
    langs=sorted(data.get('languages',{}).items(),key=lambda x:x[1],reverse=True)
    if len(langs)>5: langs=langs[:4]+[('Other',sum(v for _,v in langs[4:]))]
    total=sum(v for _,v in langs); colors=[ORANGE,SAGE,BUTTER,BLUSH,'#D7C7AE']; cx,cy=190,233;start=-math.pi/2
    if not total:
        s.add(f'<ellipse cx="{cx}" cy="{cy}" rx="122" ry="70" fill="none" stroke="{BORDER}" stroke-width="35"/>');s.text(cx,cy+5,'n/a',28,'b800',MUTED,'middle');s.lines(352,196,'Language bytes will update from GitHub.',220,18,color=MUTED);s.write();return
    # Extrusion first, with the front half visible beneath the roof.
    for i,(name,value) in enumerate(langs):
        end=start+math.tau*value/total-.004
        s.add(f'<path d="{donut_path(cx,cy,135,78,69,39,start,end,22)}" fill="{colors[i]}" opacity=".45"/>');start=end+.004
    start=-math.pi/2
    for i,(name,value) in enumerate(langs):
        end=start+math.tau*value/total-.004;color=colors[i]
        s.add(f'<g style="animation:slice 6s ease-out {i*.15}s infinite">')
        if i==0:s.add('<animateTransform attributeName="transform" type="translate" values="0 0;0 -9;0 0" dur="6s" repeatCount="indefinite"/>')
        s.add(f'<path d="{donut_path(cx,cy,135,78,69,39,start,end)}" fill="{color}" stroke="{BG}" stroke-width="2"/>');s.add('</g>')
        y=167+i*39;s.circle(356,y-5,5,color);s.text(372,y,fit(name,145,17),17,'b700');s.text(584,y,f'{value/total:.1%}',14,'m400',MUTED,'end')
        start=end+.004
    s.text(cx,cy-2,'PUBLIC',12,'m400',MUTED,'middle');s.text(cx,cy+18,'SOURCE',12,'m400',MUTED,'middle');s.text(40,393,'Owned public repositories / language bytes',11,'m400',MUTED);s.write()

def streak_values(data):
    counts={dt.date.fromisoformat(d['date']):d['count'] for d in data['days']};today=dt.date.fromisoformat(data['updated'])
    ordered=sorted(counts);longest=0;run=0;best=(None,None);runstart=None
    for day in ordered:
        if counts[day]>0:
            if not run:runstart=day
            run+=1
            if run>longest:longest=run;best=(runstart,day)
        else:run=0
    endpoint=today if counts.get(today,0)>0 else today-dt.timedelta(days=1);current=0;day=endpoint
    while counts.get(day,0)>0:current+=1;day-=dt.timedelta(days=1)
    return current,longest,(endpoint-dt.timedelta(days=current-1),endpoint) if current else (None,None),best

def date_range(pair):
    a,b=pair
    return 'No active run' if not a else a.strftime('%d %b')+' - '+b.strftime('%d %b %Y')

def streak(data):
    s=SVG('06-streak',320,title='05 / SHOW UP. BUILD. REPEAT.',accent=BUTTER);cur,longest,current,best=streak_values(data)
    for x in [427,853]:s.line(x,85,x,261)
    s.text(213,145,num(data['contributions']),51,'b800',TEXT,'middle');s.text(213,181,'TOTAL CONTRIBUTIONS',13,'m400',MUTED,'middle')
    days,_=calendar(data);s.text(213,222,days[0][0].strftime('%b %Y')+' - '+data['updated'][:7],12,'m400',MUTED,'middle')
    s.circle(640,160,77,'none',extra=f'stroke="{BORDER}" stroke-width="4"');progress=min(1,cur/30)
    s.circle(640,160,77,'none',extra=f'stroke="{ORANGE}" stroke-width="4" stroke-dasharray="{max(4,progress*484):.1f} 484" transform="rotate(-90 640 160)"')
    s.add(f'<path d="M640 93c11 14 9 18 6 25 10-4 14-11 11-21 23 21 19 44-1 48-17 8-39-2-34-22 1-8 6-13 11-18-1 10 0 14 5 16 5-5 6-17 2-28Z" fill="{ORANGE}" class="pulse"/>')
    s.text(640,192,num(cur),45,'b800',ORANGE,'middle');s.text(640,261,'CURRENT STREAK / '+date_range(current),11,'m400',MUTED,'middle')
    s.text(1066,145,num(longest)+(' day' if longest==1 else ' days'),48,'b800',SAGE,'middle');s.text(1066,181,'LONGEST STREAK',13,'m400',MUTED,'middle');s.text(1066,222,date_range(best),12,'m400',MUTED,'middle')
    s.text(40,296,'Streaks are calculated over the displayed year.',10,'m400',MUTED);s.status(data);s.write()

def tetris(data):
    s=SVG('07-contribution-tetris',376,title='06 / CONTRIBUTION TETRIS',subtitle='Every day is another block.',accent=ORANGE)
    days,today=calendar(data);max_=max(n for _,n in days);x0,y0,step=100,176,21;size=15
    s.text(1240,45,num(data['contributions'])+' CONTRIBUTIONS',12,'m400',SAGE,'end')
    s.line(83,122,1224,122,'#484339',extra='stroke-width="6"');s.line(83,131,1224,131,'#252522',extra='stroke-width="2"')
    s.add('<g transform="translate(109 0)"><animateTransform attributeName="transform" type="translate" values="109 0;1201 0;1201 0;109 0" keyTimes="0;.62;.88;1" dur="16s" repeatCount="indefinite"/>')
    s.rect(-18,109,37,20,BUTTER,5);s.circle(-9,131,3,'#8E723A');s.circle(9,131,3,'#8E723A');s.line(0,130,0,149,BUTTER,extra='stroke-width="2"');s.add(f'<path d="M-9 148v11l8 5m10-16v11l-8 5" fill="none" stroke="{BUTTER}" stroke-width="2"/>');s.rect(-5,150,10,10,ORANGE,2);s.add('</g>')
    maxday=max(days,key=lambda x:x[1]);lastmonth=None
    for col in range(53):
        first=days[col*7][0]
        month=first.strftime('%b')
        if month!=lastmonth and col<51:
            if col>0 or first.day<8:s.text(x0+col*step,y0-13,month,10,'m400',MUTED)
            lastmonth=month
        for row in range(7):
            day,n=days[col*7+row];x=x0+col*step;y=y0+row*step
            if day>today:color='#141619'
            else:color=heat(n,max_)
            start=.3+col*1.13
            if row==0:s.rules.append(f'@keyframes block-{col}{{0%,{start:.2f}%{{opacity:0;transform:translateY(-160px)}}{start+3:.2f}%{{opacity:1;transform:translateY(4px)}}{start+4:.2f}%,78%{{opacity:1;transform:translateY(0) scale(1)}}88%,100%{{opacity:0;transform:scale(1.3)}}}}')
            s.add(f'<g><title>{day.isoformat()}: {n} contributions</title>')
            s.rect(x,y,size,size,color,3,extra=f'style="transform-origin:{x+7.5}px {y+7.5}px;animation:block-{col} 16s cubic-bezier(.22,.8,.3,1) infinite"')
            s.add('</g>')
            if day==today:s.rect(x-2,y-2,size+4,size+4,'none',4,extra=f'stroke="{ORANGE}" stroke-width="1.5" class="pulse"')
    for row,label in [(1,'Mon'),(3,'Wed'),(5,'Fri')]:s.text(43,y0+row*step+12,label,10,'m400',MUTED)
    s.defs+=['<linearGradient id="sweep"><stop stop-color="white" stop-opacity="0"/><stop offset=".5" stop-color="white" stop-opacity=".24"/><stop offset="1" stop-color="white" stop-opacity="0"/></linearGradient>',f'<mask id="grid-mask"><rect x="{x0}" y="{y0}" width="1110" height="142" fill="white"/></mask>']
    s.add('<g mask="url(#grid-mask)">');s.rect(100,176,90,142,'url(#sweep)',extra='class="sweep"');s.add('</g>')
    s.text(100,349,'PEAK / '+maxday[0].isoformat()+' / '+str(maxday[1])+' contributions',11,'m400',MUTED)
    s.text(991,349,'Less',10,'m400',MUTED)
    for i,color in enumerate(HEAT):s.rect(1028+i*23,337,16,16,color,3)
    s.text(1200,349,'More',10,'m400',MUTED,'end');s.write()

def activity(data):
    s=SVG('08-activity',370,title='07 / CONTRIBUTION ACTIVITY',subtitle='The last 60 days, in perspective.',accent=BUTTER)
    end=dt.date.fromisoformat(data['updated']);counts={d['date']:d['count'] for d in data['days']};days=[end-dt.timedelta(days=59-i) for i in range(60)];vals=[counts.get(d.isoformat(),0) for d in days];max_=max(vals or [1]);ridge=[];basey=282
    for i in range(0,61,6):
        x=70+i*18.8;s.line(x,basey,x+38,basey-36,'#25272B')
    for j in range(5):s.line(70+j*9,basey-j*8,1180+j*9,basey-j*8,'#25272B')
    for i,n in enumerate(vals):ridge.append((70+i*18.8,basey-6-n/max(1,max_)*133))
    s.defs+=['<linearGradient id="ribbon-front" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#FF8A3D" stop-opacity=".75"/><stop offset="1" stop-color="#FF8A3D" stop-opacity=".04"/></linearGradient>']
    path='M'+' L'.join(f'{f(x)} {f(y)}' for x,y in ridge)
    s.add(f'<g style="transform-origin:640px {basey}px;animation:grow 8s ease-in-out infinite"><path d="{path}L{f(ridge[-1][0])} {basey}L70 {basey}Z" fill="url(#ribbon-front)"/>')
    for i,((x,y),(xx,yy)) in enumerate(zip(ridge,ridge[1:])):
        color=BUTTER if vals[i]<max_/2 else ORANGE
        s.add(f'<path d="M{f(x)} {f(y)}L{f(xx)} {f(yy)}l24-21L{f(x+24)} {f(y-21)}Z" fill="{color}" opacity=".8" stroke="{BG}" stroke-width=".4"/>')
    relative_path='M'+' L'.join(f'{f(x-ridge[-1][0])} {f(y-ridge[-1][1])}' for x,y in ridge)
    s.add(f'<path d="{path}" fill="none" stroke="{BUTTER}" stroke-width="2"/><circle r="4" cx="{f(ridge[-1][0])}" cy="{f(ridge[-1][1])}" fill="{TEXT}"><animateMotion path="{relative_path}" dur="12s" repeatCount="indefinite"/></circle></g>')
    peak=vals.index(max(vals));px,py=ridge[peak];tagx=min(1080,max(82,px));s.pill(tagx, max(104,py-44),'PEAK '+str(vals[peak]),BUTTER)
    s.text(70,321,days[0].strftime('%d %b'),12,'m400',MUTED);s.text(1200,321,days[-1].strftime('%d %b %Y'),12,'m400',MUTED,'end');s.status(data);s.write()

def trophies(data):
    s=SVG('09-trophy-cabinet',420,title='08 / THE TROPHY CABINET',subtitle='Small wins. Long game.',accent=BUTTER)
    years=max(0,(dt.date.fromisoformat(data['updated'])-dt.date.fromisoformat(data['created_at'][:10])).days/365.25)
    metrics=[('COMMITS',data.get('commits'),[1,100,1000]),('STARS',data.get('stars'),[1,50,500]),('PRs',data.get('prs'),[1,20,200]),('REPOS',data.get('repositories'),[1,10,50]),('FOLLOWERS',data.get('followers'),[1,25,250]),('ISSUES',data.get('issues'),[1,20,200]),('YEARS',years,[1,3,5])]
    for i,(label,value,thresholds) in enumerate(metrics):
        x=119+i*174;tier=sum((value or 0)>=t for t in thresholds);metal=['#776F65','#C58A59','#CCD0D2',BUTTER][tier];rank=['START','III','II','I'][tier]
        s.defs.append(f'<linearGradient id="metal-{i}" x1="0" y1="0" x2="1" y2="0"><stop stop-color="{metal}"/><stop offset=".3" stop-color="#FFF2D0"/><stop offset=".52" stop-color="{metal}"/><stop offset="1" stop-color="#6C573B"/></linearGradient>')
        s.add(f'<path d="M{x-64} 110l-15 161h158l-15-161Z" fill="{metal}" opacity=".035"/>')
        s.add(f'<path d="M{x-62} 276l29-15h94l-28 15Z" fill="#34312A"/><path d="M{x-62} 276h95v18h-95Z" fill="#222326"/><path d="M{x+33} 276l28-15v18l-28 15Z" fill="#15171A"/>')
        s.add(f'<g style="animation:float {4+i*.2}s ease-in-out infinite">')
        s.add(f'<path d="M{x-25} 152h50l-5 48q-20 25-40 0Z" fill="url(#metal-{i})"/><path d="M{x-25} 161h-18c-4 25 8 32 22 31m46-31h18c4 25-8 32-22 31" fill="none" stroke="{metal}" stroke-width="5"/>')
        s.rect(x-5,215,10,22,metal,2);s.add(f'<ellipse cx="{x}" cy="242" rx="26" ry="6" fill="url(#metal-{i})"/>');s.text(x,187,rank,13,'m400','#4D3C27','middle');s.add('</g>')
        shown=f'{years:.1f}' if label=='YEARS' else num(value)
        s.text(x,324,shown,29,'b800',metal,'middle');s.text(x,347,label,11,'m400',MUTED,'middle');s.rect(x-52,365,104,4,BORDER,2)
        nxt=next((t for t in thresholds if (value or 0)<t),thresholds[-1]);s.rect(x-52,365,104*min(1,(value or 0)/nxt),4,metal,2)
    s.text(40,398,'Custom milestones / unearned trophies remain muted / n/a = API access pending',10,'m400',MUTED);s.write()

def achievements(data):
    s=SVG('10-achievements',278,title='09 / GITHUB ACHIEVEMENTS',subtitle='Badges from the journey.',accent=BLUSH)
    items=data.get('achievements',[])[:7]
    if not items:
        s.add(f'<path d="M90 130l34 20v40l-34 20-34-20v-40Z" fill="#1C1E22" stroke="{BORDER}" stroke-width="2"/>')
        s.add(f'<path d="m76 169 9 9 19-21" fill="none" stroke="{MUTED}" stroke-width="3"/>')
        s.text(160,158,'Ready for the next milestone.',24,'b700');s.text(160,193,'No verified achievement badges available to display.',15,'m400',MUTED)
        s.text(40,249,'GitHub may hide this page or change its public markup. Earned badges are never guessed.',11,'m400',MUTED)
    for i,item in enumerate(items):
        x=105+i*175;y=165;color=ACCENTS[i%4]
        s.add(f'<g style="animation:pop 4s ease-out {i*.15}s infinite"><g class="flip"><path d="M{x} {y-47}l40 23v47l-40 23-40-23v-47Z" fill="#202124" stroke="{color}" stroke-width="2"/>')
        # Original line glyph, not an imitation official achievement artwork.
        s.add(f'<path d="m{x-19} {y-4} 13 13 25-28m-34 35h28" fill="none" stroke="{color}" stroke-width="4" stroke-linecap="round"/>');s.add('</g>')
        if item.get('tier',1)>1:s.pill(x+18,y-51,'x'+str(item['tier']),BG,color)
        s.text(x,y+75,fit(item['name'],158,13,'m400'),13,'m400',TEXT,'middle');s.add('</g>')
    s.write()

def solid_defs(s,color):
    s.defs += ['<linearGradient id="shine" x1="0" y1="0" x2="1" y2="0"><stop stop-color="white" stop-opacity="0"/><stop offset=".5" stop-color="white" stop-opacity=".22"/><stop offset="1" stop-color="white" stop-opacity="0"/></linearGradient>', f'<clipPath id="solid-clip"><rect x="1" y="1" width="{s.w-2}" height="{s.h-2}" rx="18"/></clipPath>']
    s.rect(1,1,s.w-2,s.h-2,color,18);s.add('<g clip-path="url(#solid-clip)">');s.rect(0,0,120,s.h,'url(#shine)',extra='class="sweep"');s.add('</g>')

def coding(data):
    for i,p in enumerate(CFG['coding']):
        color=ACCENTS[i];s=SVG(f'11-coding-{i+1}',244,630);solid_defs(s,color)
        s.add('<g opacity=".085" class="float">');s.logo(p['name'],415,29,190,color=BG);s.add('</g>');s.logo(p['name'],33,30,29,color=BG);s.text(77,54,p['name'],27,'b800',BG)
        s.text(35,128,num(p['count']) if p['count'] is not None else '--',51,'b800',BG)
        s.text(35,159,'PROBLEMS SOLVED' if p['count'] is not None else 'PROFILE NOT LINKED YET',12,'m400','#453D31')
        s.rect(35,188,550,6,BG,3,extra='opacity=".15"')
        if p['count'] is not None:s.rect(35,188,550*min(1,p['count']/p['goal']),6,BG,3)
        s.text(35,220,'Keep learning. Keep solving.' if p['url'] else 'Add your profile when ready.',12,'m400','#453D31');s.write()

def projects(data):
    for i,p in enumerate(CFG['projects']):
        color=ACCENTS[i];s=SVG(f'12-project-{i+1}',294,630);solid_defs(s,color)
        label='DEPARTMENT WINNER #1' if p.get('award') else ('FEATURED BUILD' if p.get('is_project',True) else 'ON THE HORIZON')
        s.logo('GitHub',34,28,25,color=BG);s.text(75,48,label,12,'m400','#453D31')
        pillw=width(p['visibility'],10,'m400')+24;s.pill(593-pillw,27,p['visibility'],BG,'#FFFFFF55',10)
        title_size=min(30,558/max(1,width(p['name'],1,'b800')))
        s.text(34,104,p['name'],title_size,'b800',BG)
        s.lines(34,143,p['description'],550,18,'b500','#302B25',limit=2,leading=1.32)
        if p.get('award'):s.text(34,191,fit(p['award'],550,14,'b700'),14,'b700','#302B25')
        s.pill(34,202,p['language'],BG,'#FFFFFF55',11)
        for j,tech in enumerate(p['tech']):
            s.circle(48+j*42,262,15,'#FFFFFF66');s.logo(tech,39+j*42,253,18,color=BG)
        s.text(590,267,'VIEW REPOSITORY' if p['url'] else 'LINK TO BE ADDED',10,'m400','#453D31','end');s.write()

def buttons(data):
    links=[('GitHub','GitHub','https://github.com/'+CFG['username']),('LinkedIn','LinkedIn',CFG['linkedin']),('Email','Gmail','mailto:'+CFG['email'])]+[(p['name'],p['name'],p['url']) for p in CFG['coding']]
    for i,(label,brand,url) in enumerate(links):
        s=SVG(f'13-link-{i+1}',76,170);s.logo(brand,15,20,23,color=ACCENTS[i%4] if url else MUTED)
        s.text(50,35,label,12,'b700');s.text(50,53,'CONNECT' if url else 'NOT LINKED',7,'m400',MUTED)
        s.rect(18,66,134,2,ACCENTS[i%4] if url else BORDER,1,extra='class="pulse"');s.write()
    s=SVG('14-footer',133);s.text(640,58,"Thanks for stopping by - let's build something that scales.",21,'m400',TEXT,'middle',extra='clip-path="url(#footer-typing)"')
    s.defs.append('<clipPath id="footer-typing"><rect x="130" y="28" width="1030" height="40"><animate attributeName="width" values="0;1030;1030" keyTimes="0;.6;1" dur="12s" repeatCount="indefinite"/></rect></clipPath>')
    s.text(640,99,'BENGALURU / '+CFG['username']+' / BUILT WITH INTENT',11,'m400',MUTED,'middle');s.write()
    return links

def readme(links):
    def img(name,alt,w='100%'):return f'<img src="profile/cards/{name}.svg" width="{w}" alt="{html.escape(alt,quote=True)}" />'
    def full(name,alt):return '<p align="center">\n  '+img(name,alt)+'\n</p>'
    def pair(a,b,aa,bb):return '<p align="center">\n  '+img(a,aa,'49%')+'\n  '+img(b,bb,'49%')+'\n</p>'
    out=['<!-- Generated by profile/render.py. Personal details live in profile/config.json. -->',full('01-header',CFG['name']+' - '+', '.join(CFG['roles'])),f'<p align="center"><img src="https://komarev.com/ghpvc/?username={CFG["username"]}&amp;label=PROFILE+VIEWS&amp;color=FF8A3D&amp;style=flat" alt="Profile views" /></p>',full('02-about','About Shashank: full-stack, AI engineering, and B.E. Computer Science (AI & ML), 2023-2027'),full('03-tech-stack','36 technologies across frontend, backend, cloud and AI')]
    skills='''<details>\n<summary>Skills, education and project details</summary>\n\n**Education:** B.E. Computer Science Engineering (Artificial Intelligence & Machine Learning), JSS Academy of Technical Education, Bengaluru, 2023–2027.\n\n- **Languages:** Java, JavaScript, TypeScript, Python.\n- **Frontend:** React, Next.js, HTML, CSS, Tailwind CSS, Bootstrap.\n- **Backend:** Node.js, Express, FastAPI, REST APIs.\n- **Databases:** MongoDB, MySQL, Firebase Firestore, Supabase.\n- **AI/ML:** TensorFlow/Keras, Hugging Face Transformers, RAG, vector search, Gemini embeddings.\n- **Tools:** Git, GitHub, Vercel, Postman, Cloudinary, Firebase Authentication.\n- **Core concepts:** Data structures and algorithms, object-oriented programming.\n\n**Projects:** NewsScope AI (news intelligence and accessible voice tools); Real-Time Monocular Depth Estimation (**Final Year Major Project — Department Winner #1**; MiDaS/DPT, PyTorch and OpenCV); ConnectVerse (a full-stack social platform). Repository links will be added as available.\n\n</details>'''
    out.extend([skills,pair('04-stats','05-languages','GitHub statistics','Most used languages by source bytes')])
    for name,alt in [('06-streak','Contribution streaks'),('07-contribution-tetris','Real GitHub contribution calendar'),('08-activity','Contribution activity for 60 days'),('09-trophy-cabinet','Custom GitHub milestone trophies'),('10-achievements','Verified GitHub achievements')]:out.append(full(name,alt))
    for start in range(0,len(CFG['coding']),2):
        line='<p align="center">\n'
        for i in range(start,min(start+2,len(CFG['coding']))):
            p=CFG['coding'][i];im=img(f'11-coding-{i+1}',p['name']+' - '+('profile not linked' if not p['url'] else 'coding profile'),'49%')
            line+='  '+(f'<a href="{esc(p["url"])}">{im}</a>' if p['url'] else im)+'\n'
        out.append(line+'</p>')
    for row in range(2):
        line='<p align="center">\n'
        for i in [row*2,row*2+1]:
            p=CFG['projects'][i];im=img(f'12-project-{i+1}',p['name']+': '+p['description'],'49%')
            line+='  '+(f'<a href="{esc(p["url"])}">{im}</a>' if p['url'] else im)+'\n'
        out.append(line+'</p>')
    line='<p align="center">\n'
    for i,(label,brand,url) in enumerate(links):
        button_width=f'{min(23.5,94/max(1,len(links))):.1f}%'
        im=img(f'13-link-{i+1}',label+(' - not linked yet' if not url else ''),button_width)
        line+='  '+(f'<a href="{esc(url)}">{im}</a>' if url else im)+'\n'
    out.extend([line+'</p>',full('14-footer',"Thanks for stopping by - let's build something that scales."),'<!-- GitHub data: public activity. Custom ranks are not official GitHub awards. -->'])
    content='\n\n'.join(out)+'\n'
    (ROOT/'README.md').write_text(content)
    preview='''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Shashank Kumar / GitHub Profile Preview</title><style>*{box-sizing:border-box}body{margin:0;background:#08090B;color:#F3EEE6;font:16px system-ui,sans-serif}main{max-width:1100px;margin:0 auto;padding:32px 16px 60px}p{margin:14px 0;line-height:0}p img{vertical-align:top}header{padding:12px 0 24px;line-height:1.5}header strong{color:#FF8A3D}header small{display:block;color:#A29C94}a{color:inherit}img{max-width:100%;height:auto}@media(max-width:600px){main{padding:16px 8px}p{margin:8px 0}}</style><main><header><strong>Shashank Kumar / GitHub profile</strong><small>Animated SVG preview. Unavailable metrics and links are marked. Honors your device's reduced-motion setting.</small></header>'''
    # The README contains an accessible Markdown details section. Render it as
    # ordinary HTML in the local preview, without adding a Markdown dependency.
    preview_content=content.replace(skills,'<details style="line-height:1.6;padding:16px"><summary>Skills, education and projects</summary><p style="line-height:1.6">'+esc(CFG['degree'])+' / '+esc(CFG['college'])+' / '+esc(CFG['years'])+'</p><p style="line-height:1.6">'+esc(', '.join(t for r in CFG['stack_rings'] for t in r['tools']))+'</p></details>')
    preview+=re.sub(r'<!--.*?-->','',preview_content,flags=re.S)
    (ROOT/'preview.html').write_text(preview+'</main></html>')

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--offline',action='store_true');parser.add_argument('--sample',action='store_true');args=parser.parse_args()
    CARDS.mkdir(parents=True,exist_ok=True)
    data=fetch_data(args.offline,args.sample)
    # Regenerate configurable groups so removed platforms leave no stale cards.
    for pattern in ['11-coding-*.svg','13-link-*.svg']:
        for card in CARDS.glob(pattern):card.unlink()
    if not (CARDS/'avatar.png').exists() and (PROFILE/'avatar.png').exists(): (CARDS/'avatar.png').write_bytes((PROFILE/'avatar.png').read_bytes())
    for render in [header,about,stack,stats,languages,streak,tetris,activity,trophies,achievements,coding,projects]:render(data)
    readme(buttons(data))
    print(f'Rendered {len(list(CARDS.glob("*.svg")))} cards for {CFG["username"]} ({"static" if STATIC else "animated"}); data: {data["source"]}, {data["updated"]}.')

if __name__=='__main__':main()
