"""Draw OVERVIEW.html, the page that explains the project to its owner, from brief.json.

check-brief.py imports this file and writes the page when the brief passes. The page is one file without network requests,
readable in a chat and in a browser, light or dark. Everything on it comes from "explain" and the entries that it points
at, so there is no second place to keep up to date. Python 3.9 or newer, standard library only.
"""
import html
import re
from collections import Counter

LEVELS = {'easy': ('ง่าย', 1), 'medium': ('ปานกลาง', 2), 'hard': ('ยาก', 3)}
STATE = {
    'draft': ('ฉบับแรก', 'ตีความจากเอกสารแล้ว ยังค้นข้อมูลไม่เสร็จ'),
    'blocked': ('รอคำตอบ', 'มีคำถามที่ต้องได้คำตอบก่อนไปต่อ'),
    'interpreted': ('ตีความแล้ว', 'ยังไม่ได้ค้นว่ามีใครทำแล้วบ้างและควรใช้เทคโนโลยีอะไร'),
    'ready': ('เริ่มวางแผนได้', 'อ่านเอกสารและค้นข้อมูลแล้ว'),
    'no_viable_option': ('ยังไม่มีทางที่ผ่าน', 'ทุกทางเลือกติดข้อจำกัดอย่างน้อยหนึ่งข้อ'),
}
REVIEW = {'independent': 'ตรวจทานแล้วโดย AI อีกตัวที่ไม่ได้เขียนหน้านี้', 'self': 'ทบทวนเอง ยังไม่มีคนอื่นตรวจ'}
CODES = {'R': 'ข้อกำหนด', 'G': 'เรื่องที่เอกสารไม่พูดถึง', 'S': 'สิ่งที่เราถือว่าจริงไปก่อน', 'Q': 'คำถามถึงลูกค้า',
         'C': 'ผลค้นคว้าพร้อมแหล่งที่มา', 'A': 'คำตอบที่ได้มาแล้ว'}
KIND = {'today': 'วันนี้', 'new': 'เมื่อมีระบบใหม่'}
WAITING = {  # why a part of the page is still empty
    'draft': 'กำลังค้นข้อมูล หน้านี้จะอัปเดตเมื่อเสร็จ',
    'blocked': 'ยังสรุปส่วนนี้ไม่ได้ รอคำตอบของคำถามที่ต้องได้คำตอบก่อนเริ่ม',
    'interpreted': 'ยังไม่ได้ค้น เพราะรอบนี้ตีความเอกสารอย่างเดียว',
    'no_viable_option': 'ยังไม่มีทางที่ผ่านทุกข้อจำกัด',
}

STYLE = '''
.ov{--ink:light-dark(#1f4396,#9db8ff);--ink-soft:light-dark(#e9eefb,#1e2946);--mark:light-dark(#ffe27a,#6d5a14);
--stop:light-dark(#a92d1c,#ff9c88);--stop-soft:light-dark(#fcebe7,#3d211c);--ok:light-dark(#17694a,#7ed6ad);
--paper:var(--background,light-dark(#fff,#15171c));--text:var(--foreground,light-dark(#1b1d23,#e9eaee));
--sheet:color-mix(in srgb,var(--text) 5%,var(--paper));--quiet:var(--muted-foreground,light-dark(#5a5f6b,#a4a9b5));
--line:color-mix(in srgb,var(--text) 16%,var(--paper));--round:var(--radius,8px);
color:var(--text);font:400 16px/1.75 "IBM Plex Sans Thai Looped","Sarabun","Thonburi","Leelawadee UI","Noto Sans Thai",
var(--font-sans,system-ui),sans-serif;overflow-wrap:anywhere}
html{background:var(--background,light-dark(#fff,#15171c))}
html.solo body{margin:0}
html.solo .ov{max-width:980px;margin:0 auto;padding:40px 24px 80px}
.ov *{box-sizing:border-box}
.ov h1,.ov h2,.ov h3,.ov .lead,.ov .stamp,.ov .lane{font-family:"Sukhumvit Set","Leelawadee UI","Noto Sans Thai",
var(--font-sans,system-ui),sans-serif}
.ov h1{font-size:clamp(1.55rem,4.6vw,2.2rem);line-height:1.4;font-weight:700;margin:0 0 .5rem;text-wrap:balance}
.ov h2{font-size:1.4rem;line-height:1.45;font-weight:700;margin:0 0 .75rem}
.ov h3{font-size:1.05rem;line-height:1.5;font-weight:700;margin:0 0 .25rem}
.ov p{margin:0 0 .75rem;max-width:46em}
.ov section{margin-top:3rem}
.ov ul,.ov ol{margin:0;padding-left:1.25rem}
.ov li{margin:.25rem 0}
.ov a{color:var(--ink)}
.ov :focus-visible{outline:2px solid var(--ink);outline-offset:2px;border-radius:3px}
.ov .quiet{color:var(--quiet);font-size:.9rem}
.ov .stamp{display:inline-block;border:2px solid var(--ink);color:var(--ink);border-radius:4px;padding:0 .6rem;
font-weight:700;font-size:.95rem;line-height:1.7;transform:rotate(-1.5deg);margin-right:.6rem}
.ov .state{margin-bottom:1.5rem}
.ov .lead{font-size:1.2rem;line-height:1.75;font-weight:500}
.ov .pair{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(260px,100%),1fr));gap:1rem 2rem}
.ov ul:empty,.ov .facts:empty{display:none}
.ov .facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:.75rem 1.5rem;margin:1.5rem 0 0;
padding:1rem 0;border-block:1px solid var(--line)}
.ov .facts dt{color:var(--quiet);font-size:.85rem}
.ov .facts dd{margin:0;font-weight:700;font-size:1.05rem;line-height:1.5}
.ov .toc{display:flex;flex-wrap:wrap;gap:.25rem 1.1rem;margin-top:1.25rem;font-size:.92rem}
.ov .story{background:var(--sheet);border-radius:var(--round);padding:1rem 1.25rem;margin:1rem 0}
.ov .story p:last-child{margin-bottom:0}
.ov .rows>*{padding:1rem 0;border-top:1px solid var(--line)}
.ov .rows>*:last-child{border-bottom:1px solid var(--line)}
.ov .rows p{margin-bottom:.35rem}
.ov .head{display:flex;flex-wrap:wrap;gap:.15rem 1rem;justify-content:space-between;align-items:baseline}
.ov .level{white-space:nowrap;font-size:.88rem;font-weight:600}
.ov .level i{display:inline-block;width:.6rem;height:.6rem;border-radius:50%;border:1.5px solid currentColor;margin-right:.2rem}
.ov .level i.on{background:currentColor}
.ov .easy{color:var(--ok)}.ov .medium{color:var(--text)}.ov .hard{color:var(--stop)}
.ov details{display:inline-block;vertical-align:top;margin:.35rem 1.5rem 0 0}
.ov details[open]{display:block;margin-right:0}
.ov summary{cursor:pointer;color:var(--ink);font-size:.92rem;width:fit-content}
.ov details[open]>summary{margin-bottom:.4rem}
.ov .must{color:var(--stop);font-weight:700}
.ov .term{color:inherit;text-decoration:none;background:linear-gradient(transparent 62%,var(--mark) 62%,var(--mark) 94%,
transparent 94%);cursor:help}
.ov .cite{font-size:.78rem;font-family:var(--font-mono,ui-monospace,monospace);text-decoration:none;color:var(--ink);
background:var(--ink-soft);border-radius:3px;padding:0 .3rem;margin-left:.2rem;white-space:nowrap}
.ov .ref{font-size:.78rem;font-family:var(--font-mono,ui-monospace,monospace);color:var(--quiet);white-space:nowrap}
.ov .draw{container-type:inline-size;margin:1rem 0 2rem}
.ov .flow{position:relative;display:grid;gap:30px 0}
.ov .draw svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;overflow:visible}
.ov .draw path{fill:none;stroke:var(--ink);stroke-width:1.6}
.ov .draw marker path{fill:var(--ink);stroke:none}
.ov .lane{font-weight:700;text-align:center;padding:.4rem .5rem;border-bottom:3px solid var(--ink);line-height:1.4;
margin:0 6px;align-self:end}
.ov .track{background:var(--sheet);grid-row:1/-1;margin:0 6px;border-radius:var(--round)}
.ov .step{position:relative;margin:0 14px;background:var(--paper);border:1px solid var(--line);border-radius:var(--round);
padding:.6rem .7rem .6rem;font-size:.92rem;line-height:1.6}
.ov .step b{color:var(--ink);font-variant-numeric:tabular-nums;margin-right:.3rem}
.ov .step .who{display:none;font-weight:700;font-size:.82rem;color:var(--quiet)}
.ov .step .turn{display:block;margin-top:.35rem;color:var(--stop);font-size:.86rem}
.ov .step .note{display:block;margin-top:.25rem;color:var(--quiet);font-size:.86rem}
.ov .when{display:inline-block;font-size:.82rem;font-weight:600;border:1.5px solid var(--ink);color:var(--ink);
border-radius:4px;padding:0 .45rem;margin-right:.4rem;line-height:1.6}
.ov .when.today{border-style:dashed}
.ov .flow.today .lane{border-bottom-style:dashed}
.ov .map{position:relative;display:flex;gap:56px;align-items:stretch}
.ov .zone{flex:1 1 0;min-width:0;background:var(--sheet);border-radius:var(--round);padding:.75rem;display:flex;
flex-direction:column;gap:38px;}
.ov .zone>h3{margin:0 0 -22px;font-size:.95rem;color:var(--quiet)}
.ov .node{position:relative;z-index:1;background:var(--paper);border:1px solid var(--line);border-radius:var(--round);
padding:.5rem .7rem;font-size:.92rem;line-height:1.55}
.ov .node strong{display:block}
.ov .map text{font:700 12px system-ui,sans-serif;fill:var(--paper);text-anchor:middle;dominant-baseline:central}
.ov .map circle{fill:var(--ink)}
.ov .map svg.top{z-index:2}
.ov .links{margin-top:1rem;font-size:.92rem;columns:2 280px}
.ov .time{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:1.25rem 0;list-style:none;padding:0}
.ov .time li{position:relative;border-top:3px solid var(--ink);padding:.7rem 1rem 0 0;margin:0;font-size:.92rem;line-height:1.6}
.ov .time li::before{content:"";position:absolute;top:-8px;left:0;width:13px;height:13px;border-radius:50%;
background:var(--ink)}
.ov .time strong{display:block}
.ov button{font:inherit;font-size:.92rem;color:var(--ink);background:none;border:1px solid var(--ink);
border-radius:var(--round);padding:.2rem .9rem;cursor:pointer;margin-top:1rem}
.ov button:hover{background:var(--ink-soft)}
.ov dl.terms{display:grid;grid-template-columns:minmax(100px,max-content) 1fr;gap:.6rem 1.25rem;margin:0}
.ov dl.terms dt{font-weight:700;max-width:16ch}
.ov dl.terms dd{margin:0}
.ov .tip{position:absolute;z-index:9;max-width:min(320px,90vw);background:var(--text);color:var(--paper);font-size:.88rem;
line-height:1.6;padding:.5rem .8rem;border-radius:var(--round);pointer-events:none}
.ov .table{overflow-x:auto}
.ov table{border-collapse:collapse;width:100%;font-size:.95rem;margin-top:1rem}
.ov th,.ov td{text-align:left;vertical-align:top;padding:.6rem 1rem .6rem 0;border-top:1px solid var(--line);min-width:110px}
.ov th{font-size:.85rem;color:var(--quiet);font-weight:600;border-top:0}
.ov .toc+p{margin-top:.6rem}
@container (max-width:640px){.ov .map{flex-direction:column;gap:14px}.ov .zone{gap:12px}.ov .zone>h3{margin:0}
.ov .arrows{display:none}}
@media (max-width:480px){.ov dl.terms{grid-template-columns:1fr;gap:0}.ov dl.terms dd{margin-bottom:.75rem}
.ov tr:has(th){display:none}.ov tr{display:block;border-top:1px solid var(--line);padding:.6rem 0}
.ov td{display:block;border:0;padding:0}.ov td:first-child{color:var(--quiet);font-size:.85rem}}
@media print{.ov details{display:block}.ov button{display:none}}
'''

SCRIPT = '''
(function(){
var html=document.documentElement; // a chat gives its theme and its own margins; a shared page is in a frame without either
if(window.self===window.top||!getComputedStyle(html).getPropertyValue('--background').trim())html.classList.add('solo');
var root=document.querySelector('.ov'),NS='http://www.w3.org/2000/svg',serial=0;
function add(parent,name,facts){var e=document.createElementNS(NS,name);for(var k in facts)e.setAttribute(k,facts[k]);
parent.appendChild(e);return e}
function canvas(box,cls){var s=add(box,'svg',{'aria-hidden':'true','class':cls||''}),id='head'+(++serial),
d=add(s,'defs',{}),m=add(d,'marker',{id:id,viewBox:'0 0 8 8',refX:7,refY:4,markerWidth:7,markerHeight:7,orient:'auto'});
add(m,'path',{d:'M0 0L8 4L0 8z'});return{svg:s,head:'url(#'+id+')'}}
function place(box,e){var a=box.getBoundingClientRect(),b=e.getBoundingClientRect();
return{l:b.left-a.left,r:b.right-a.left,t:b.top-a.top,b:b.bottom-a.top,x:(b.left+b.right)/2-a.left,y:(b.top+b.bottom)/2-a.top}}
function clear(box){box.querySelectorAll(':scope>svg').forEach(function(s){s.remove()})}
function flow(box){clear(box);var c=canvas(box),steps=box.querySelectorAll('.step');
for(var i=0;i+1<steps.length;i++){var a=place(box,steps[i]),b=place(box,steps[i+1]),m=(a.b+b.t)/2,
g=b.x>a.x?1:-1,q=Math.min(8,Math.abs(b.x-a.x)/2,(b.t-a.b)/2);
add(c.svg,'path',{'marker-end':c.head,d:Math.abs(a.x-b.x)<2?'M'+a.x+' '+a.b+'V'+(b.t-1):
'M'+a.x+' '+a.b+'V'+(m-q)+'Q'+a.x+' '+m+' '+(a.x+g*q)+' '+m+'H'+(b.x-g*q)+'Q'+b.x+' '+m+' '+b.x+' '+(m+q)+'V'+(b.t-1)})}}
function map(box){clear(box);if(getComputedStyle(box).flexDirection==='column')return;var c=canvas(box),top=canvas(box,'top'),used={},spots=[],
steps=[.5,.45,.55,.4,.6,.35,.65,.3,.7,.25,.75,.2,.8,.15,.85,.1,.9,.06,.94],
boxes=Array.prototype.map.call(box.querySelectorAll('.node'),function(x){return place(box,x)}),left=boxes[0].l,
links=JSON.parse(box.dataset.links).map(function(l){var a=place(box,box.querySelector('[data-node="'+l[0]+'"]')),
b=place(box,box.querySelector('[data-node="'+l[1]+'"]'));
var way=b.l>=a.r?['r','l']:a.l>=b.r?['l','r']:b.t>=a.b?['b','t']:['t','b'];
if(way[0]==='b'||way[0]==='t'){var hi=Math.min(a.b,b.b),lo=Math.max(a.t,b.t);
if(boxes.some(function(x){return x.t>=hi&&x.b<=lo&&x.l<a.r&&x.r>a.l}))way=a.l>left+9?['l','l']:['r','r']}
return{a:a,b:b,p:[l[0]+way[0],l[1]+way[1]],way:way}});
links.forEach(function(k){k.p.forEach(function(p){used[p]=used[p]||{n:0,i:0};used[p].n++})});
links.forEach(function(k,n){function port(r,side,key){var u=used[key],f=(++u.i)/(u.n+1);
return side==='r'||side==='l'?[r[side],r.t+(r.b-r.t)*f]:[r.l+(r.r-r.l)*f,r[side]]}
var s=port(k.a,k.way[0],k.p[0]),e=port(k.b,k.way[1],k.p[1]),flat=k.way[0]==='r'||k.way[0]==='l',
o=k.way[0]==='r'||k.way[0]==='b'?1:-1,around=k.way[0]===k.way[1],
w=around?40:Math.max(14,Math.abs(flat?e[0]-s[0]:e[1]-s[1])/2),z=around?-o:o,
p=[s,flat?[s[0]+o*w,s[1]]:[s[0],s[1]+o*w],flat?[e[0]-z*w,e[1]]:[e[0],e[1]-z*w],e];
var d='M'+p[0]+'C'+p[1]+' '+p[2]+' '+p[3],
line=add(c.svg,'path',{'marker-end':c.head,d:d}),size=line.getTotalLength();
function at(t){var q=line.getPointAtLength(t*size);return[q.x,q.y]}
function free(q,gap){return boxes.every(function(b){return q[0]<b.l-gap||q[0]>b.r+gap||q[1]<b.t-gap||q[1]>b.b+gap})}
var lo=Math.min(s[0],e[0]),hi=Math.max(s[0],e[0]),mid=boxes.filter(function(x){return x.l>lo+9&&x.r<hi-9});
if(flat&&!around&&mid.length&&!steps.slice(1,-1).every(function(t){var q=at(t);return mid.every(function(b){
return q[0]<b.l-2||q[0]>b.r+2||q[1]<b.t-2||q[1]>b.b+2})})){
var want=(s[1]+e[1])/2,lane=[want].concat(mid.map(function(b){return b.t-16}),mid.map(function(b){return b.b+16})).filter(function(y){
return y>6&&mid.every(function(b){return y<b.t-9||y>b.b+9})}).sort(function(x,y){return Math.abs(x-want)-Math.abs(y-want)})[0];
if(lane!==undefined){var l=Math.min.apply(0,mid.map(function(b){return b.l})),r=Math.max.apply(0,mid.map(function(b){return b.r})),
from=o>0?l:r,to=o>0?r:l,h1=(from-s[0])/2,h2=(e[0]-to)/2;
line.setAttribute('d','M'+s+'C'+[s[0]+h1,s[1]]+' '+[from-h1,lane]+' '+[from,lane]+'H'+to+'C'+[to+h2,lane]+' '+[e[0]-h2,e[1]]+' '+e);
size=line.getTotalLength()}}
var spot=steps.map(at).find(function(q){return free(q,10)&&spots.every(function(z){return Math.hypot(z[0]-q[0],z[1]-q[1])>21})})||
steps.map(at).find(function(q){return free(q,10)})||at(.5);spots.push(spot);
add(top.svg,'circle',{cx:spot[0],cy:spot[1],r:9.5});add(top.svg,'text',{x:spot[0],y:spot[1]}).textContent=n+1})}
function draw(){root.querySelectorAll('.flow').forEach(flow);root.querySelectorAll('.map').forEach(map)}
draw();if(document.fonts)document.fonts.ready.then(draw);
if(window.ResizeObserver){var o=new ResizeObserver(draw);root.querySelectorAll('.flow,.map').forEach(function(e){o.observe(e)})}
var tip;function hide(){if(tip){tip.remove();tip=null}}
function show(e){hide();var t=e.target.closest&&e.target.closest('[data-tip]');if(!t)return;tip=document.createElement('div');
tip.className='tip';tip.setAttribute('role','tooltip');tip.textContent=t.dataset.tip;root.appendChild(tip);
var r=t.getBoundingClientRect(),w=tip.getBoundingClientRect();
tip.style.left=Math.max(4,Math.min(r.left,document.documentElement.clientWidth-w.width-4))+window.scrollX+'px';
tip.style.top=(r.top-w.height-6<0?r.bottom+6:r.top-w.height-6)+window.scrollY+'px'}
root.addEventListener('mouseover',show);root.addEventListener('focusin',show);
root.addEventListener('mouseout',hide);root.addEventListener('focusout',hide);
var copy=root.querySelector('[data-copy]');if(copy)copy.addEventListener('click',function(){
var area=document.createElement('textarea');area.value=copy.dataset.copy;root.appendChild(area);area.select();
var done=false;try{done=document.execCommand('copy')}catch(x){}area.remove();
copy.textContent=done?'คัดลอกแล้ว':'คัดลอกไม่ได้ ให้ลากเลือกข้อความแทน'});
})();
'''


def visible(page):
    """The words a reader sees: no styles, scripts, tags or tooltips."""
    page = re.sub(r'(?s)<(style|script|title)\b.*?</\1>', ' ', page)
    page = re.sub(r'(</(?:b|strong|span|i)>|<br>)(?=[^\s<])', r'\1 ', page)  # set apart on the page, so not one word
    return html.unescape(re.sub(r'<[^>]+>', '', re.sub(r'</(?:p|li|dt|dd|td|th|h\d|div|summary|dl|ul|ol)>', '\n', page)))


class Page:
    def __init__(self, brief, inventory):
        self.brief, self.names = brief, {s['id']: s['name'] for s in inventory}
        self.e = brief['explain']
        self.claims = {c['id']: c for c in brief['claims']}
        self.said = {row['id']: row['text'] for key in ('requirements', 'gaps', 'assumptions', 'questions', 'answers', 'claims')
                     for row in brief[key]}
        self.out, self.toc, self.seen = [], [], set()
        terms = {str(t['term']): (n, t) for n, t in enumerate(self.e.get('terms') or [])}
        self.terms = {k.lower(): v for k, v in terms.items()}
        edge = [(r'(?<![A-Za-z0-9])' if k[0].isascii() else '') + re.escape(k) +
                (r'(?![A-Za-z0-9])' if k[-1].isascii() else '') for k in sorted(terms, key=len, reverse=True)]
        self.find = re.compile('|'.join(edge), re.I) if edge else None

    def t(self, text):
        """Escaped text. The first use of a glossary term in each section carries its explanation."""
        text = re.sub(r'\s+', ' ', str(text or ''))
        if not self.find:
            return html.escape(text)
        done, at = [], 0
        for match in self.find.finditer(text):
            number, term = self.terms[match.group().lower()]
            if number in self.seen:
                continue
            self.seen.add(number)
            done += [html.escape(text[at:match.start()]),
                     f'<a class="term" href="#term-{number}" data-tip="{html.escape(term["means"])}">'
                     f'{html.escape(match.group())}</a>']
            at = match.end()
        return ''.join(done) + html.escape(text[at:])

    def cites(self, names):
        shown = []
        for name in names or []:
            claim = self.claims[name]
            tip = html.escape(f'{claim["text"]} (ตรวจ {claim["checked"]})')
            url = html.escape(claim['source'])
            shown.append(f'<a class="cite" href="{url}" target="_blank" rel="noopener" data-tip="{tip}">{name}</a>'
                         if claim['source'].startswith('http') else
                         f'<span class="cite" tabindex="0" data-tip="{tip} ที่มา: {url}">{name}</span>')
        return ''.join(shown)

    def refs(self, names):
        """Codes such as G1. Pointing at one shows what it stands for."""
        return ' '.join(f'<span class="ref" tabindex="0" data-tip="{html.escape(" ".join(str(self.said[n]).split()))}">'
                        f'{html.escape(n)}</span>' for n in names)

    def p(self, text, kind=''):
        if text:
            self.out.append(f'<p{f" class={kind}" if kind else ""}>{self.t(text)}</p>')

    def small(self, text, label=''):
        return f'<br><span class="quiet">{label}{self.t(text)}</span>' if text else ''

    def section(self, ident, title, short):
        self.seen = set()
        self.toc.append(f'<a href="#{ident}">{short}</a>')
        self.out.append(f'</section><section id="{ident}"><h2>{title}</h2>')

    def level(self, name):
        word, count = LEVELS[name]
        dots = ''.join(f'<i{" class=on" if n < count else ""}></i>' for n in range(3))
        return f'<span class="level {name}">{dots} {word}</span>'

    def place(self, item):
        """Where something is written, the way a person would say it."""
        sid, locator = str(item['source']), str(item.get('locator') or '')
        if sid.startswith('A'):
            return f'คำตอบ {sid}'
        page = re.fullmatch(r'p(\d+)(?:-p?(\d+))?(?:\.(?:img|marks|note\d+))?', locator)
        said = f'หน้า {page.group(1)}{f" ถึง {page.group(2)}" if page.group(2) else ""}' if page else locator
        said += ' (เขียนเพิ่มบนหน้า)' if re.search(r'\.(?:marks|note\d+)$', locator) else ''
        return said if len(self.names) == 1 else f'{sid} {said}'

    def requirement(self, row):
        where = ', '.join(dict.fromkeys(self.place(x) for x in row.get('evidence') or []))
        origin = {'inferred': 'เราตีความเอง', 'owner': 'เจ้าของบอก'}.get(row['origin'], '')
        doubt = {'open': 'ยังไม่ยืนยัน', 'conflicting': 'เอกสารขัดกัน'}.get(row['status'], '')
        tail = ' · '.join(x for x in (where, origin, doubt) if x)
        proof = self.small(row.get('acceptance'), 'ตรวจรับ: ') or \
            self.small(row.get('acceptance_missing'), 'ยังตรวจรับไม่ได้ ขาด: ')
        return f'<li><span class="ref">{row["id"]}</span> {self.t(row["text"])} <span class="quiet">({html.escape(tail)})</span>' \
               f'{proof if row["scope"] != "out" else ""}</li>'

    def flow(self, flow, number):
        lanes = list(dict.fromkeys(s['who'] for s in flow['steps']))
        name = f'flow-{number}'
        self.out.append(
            f'<h3><span class="when {flow["kind"]}">{KIND[flow["kind"]]}</span>{self.t(flow["title"])}</h3><style>.ov #{name}{{grid-template-columns:repeat({len(lanes)},minmax(0,1fr))}}'
            f'@container (max-width:{150 * len(lanes)}px){{.ov #{name}{{grid-template-columns:1fr}}'
            f'.ov #{name} .lane,.ov #{name} .track{{display:none}}'
            f'.ov #{name} .step{{grid-column:1!important;grid-row:auto!important;margin:0}}'
            f'.ov #{name} .who{{display:block}}}}</style>'
            f'<div class="draw"><div class="flow {flow["kind"]}" id="{name}">')
        for column, lane in enumerate(lanes, 1):
            self.out.append(f'<div class="track" style="grid-column:{column};grid-row:1/{len(flow["steps"]) + 2}"></div>'
                            f'<div class="lane" style="grid-column:{column};grid-row:1">{html.escape(lane)}</div>')
        for row, step in enumerate(flow['steps'], 1):
            turn = step.get('else')
            back = 'กลับไป' if turn and turn['to'] <= row else 'ข้ามไป'
            turn = f'<span class="turn">ถ้า{self.t(turn["when"])} {back}ขั้น {turn["to"]}</span>' if turn else ''
            note = f'<span class="note">{self.t(step["note"])}</span>' if step.get('note') else ''
            self.out.append(f'<div class="step" style="grid-column:{lanes.index(step["who"]) + 1};grid-row:{row + 1}">'
                            f'<span class="who">{html.escape(step["who"])}</span><b>{row}</b>{self.t(step["does"])}{note}{turn}</div>')
        self.out.append('</div></div>')

    def map(self, chart):
        nodes = {n['id']: n for z in chart['zones'] for n in z['nodes']}
        order = {name: i for i, name in enumerate(nodes)}
        links = html.escape(str([[f'n{order[k["from"]]}', f'n{order[k["to"]]}'] for k in chart['links']]).replace("'", '"'))
        self.out.append(f'<h3>ส่วนประกอบของระบบ</h3><div class="draw">'
                        f'<p class="quiet arrows">ตัวเลขบนลูกศรตรงกับรายการด้านล่าง</p><div class="map" data-links="{links}">')
        for zone in chart['zones']:
            self.out.append(f'<div class="zone"><h3>{html.escape(zone["name"])}</h3>')
            self.out += [f'<div class="node" data-node="n{order[n["id"]]}"><strong>{html.escape(n["name"])}</strong>'
                         f'{self.t(n.get("does"))}</div>' for n in zone['nodes']]
            self.out.append('</div>')
        self.out.append('</div><ol class="links">')
        self.out += [f'<li>{html.escape(nodes[k["from"]]["name"])} ถึง {html.escape(nodes[k["to"]]["name"])}: '
                     f'{self.t(k["label"])}</li>' for k in chart['links']]
        self.out.append('</ol></div>')

    def questions(self):
        rows = [q for q in self.brief['questions'] if q['status'] != 'answered']
        rows.sort(key=lambda q: not q['blocking'])
        check = [s for s in self.brief['assumptions'] if s.get('confirm')]
        if not rows:
            self.p('ไม่มีคำถามค้าง')
        self.out.append('<div class="rows">')
        texts = {s['id']: s['text'] for s in self.brief['assumptions']}
        for q in rows:
            asked = self.t(q['text'])  # first, so that its terms carry the explanation
            must = f'<span class="must">ต้องได้คำตอบ{self.t(q.get("by") or "ก่อนเริ่ม")}</span> ' if q['blocking'] or q.get('by') else ''
            meanwhile = f'<p class="quiet">ระหว่างรอ เราถือว่า {self.t(texts[q["assumption"]])}</p>' \
                if q['status'] == 'assumed' else ''
            listen = ''.join(f'<li>ถ้าตอบว่า {self.t(x["answer"])}: {self.t(x["means"])}</li>' for x in q.get('listen_for') or [])
            self.out.append(f'<div><h3><span class="ref">{q["id"]}</span> {asked}</h3><p>{must}คำตอบมีผลต่อ '
                            f'{self.t(q["changes"])}</p><ul>{listen}</ul>'
                            f'<p class="quiet">คนที่ตอบได้: {self.t(q["decider"])}</p>{meanwhile}</div>')
        self.out.append('</div>')
        if check:
            self.out.append('<h3 style="margin-top:1.5rem">ขอให้ลูกค้ายืนยัน</h3><p>เรื่องที่เราเข้าใจแบบนี้ ส่งไปพร้อมคำถามเพื่อให้ลูกค้าทักถ้าไม่ตรง</p><ul>')
            self.out += [f'<li><span class="ref">{s["id"]}</span> {self.t(s["text"])}{self.small(s["if_wrong"], "ถ้าผิด: ")}</li>'
                         for s in check]
            self.out.append('</ul>')
        if rows or check:
            lines = [f'{n}. {" ".join(q["text"].split())}' for n, q in enumerate(rows, 1)]
            lines += ['', 'เรื่องที่เราเข้าใจตามนี้ ถ้าไม่ตรงช่วยแจ้งด้วย'] if check else []
            lines += [f'- {" ".join(s["text"].split())}' for s in check]
            self.out.append(f'<button type="button" data-copy="{html.escape(chr(10).join(lines).strip())}">'
                            'คัดลอกทั้งหมดไปส่งลูกค้า</button>')

    def development(self):
        pick = self.brief.get('recommendation')
        if not pick:
            self.p(WAITING[self.brief['readiness']])
        else:
            option = next(o for o in self.brief['options'] if o['id'] == pick['option'])
            self.p(option['text'], 'lead')
            self.p(f'เลือกทางนี้เพราะ {pick["why"]}')
            self.p(f'ข้อเสียที่ต้องรับ: {option["tradeoffs"]}')
            if pick.get('technology'):
                self.out.append('<div class="table"><table><tr><th>ใช้ทำอะไร</th><th>เลือก</th><th>เพราะ</th></tr>')
                self.out += [f'<tr><td>{self.t(x["for"])} {self.refs(x["serves"])}</td><td><strong>{self.t(x["pick"])}</strong></td><td>{self.t(x["why"])}'
                             f'{self.cites(x.get("claims")) or " <span class=quiet>(ความเห็นของเรา ไม่ได้ค้นยืนยัน)</span>"}</td></tr>'
                             for x in pick['technology']]
                self.out.append('</table></div>')
            self.p(f'จะเปลี่ยนใจเมื่อ {pick["change_mind"]}')
        others = [o for o in self.brief['options'] if not pick or o['id'] != pick['option']]
        if others:
            self.out.append('<h3>ทางอื่นที่ดูแล้ว</h3><ul>')
            for o in others:
                verdict = '' if o['passes'] else f'<span class="must">ไม่ผ่าน (ติดข้อ {self.refs(o["cut_by"])})</span> '
                self.out.append(f'<li><strong>{self.t(o["text"])}</strong> {verdict}{self.t(o.get("tradeoffs"))}'
                                f'{self.cites(o.get("claims"))}</li>')
            self.out.append('</ul>')

    def render(self):
        e, brief = self.e, self.brief
        rows = {r['id']: r for r in brief['requirements']}
        self.section('what', 'โปรเจกต์นี้คืออะไร', 'คืออะไร')
        self.p(e['what'], 'lead')
        self.out.append(f'<div class="story"><h3>ตัวอย่างการใช้งานจริง</h3><p>{self.t(e["example"])}</p></div>')
        for x in (e.get('hidden') or [])[:1]:  # the worst one comes first, and must not wait for the middle of the page
            self.out.append(f'<p><strong>เรื่องแรกที่ต้องรู้:</strong> {self.t(x["text"])} <a href="#hidden">ดูเหตุผลและสิ่งที่ต้องทำ</a></p>')

        self.section('wants', 'ลูกค้าต้องการอะไร', 'ลูกค้าต้องการอะไร')
        self.out.append(f'<div class="pair"><div><h3>ปัญหาวันนี้</h3><p>{self.t(e["problem"])}</p></div>'
                        f'<div><h3>เป้าหมาย</h3><p>{self.t(e["goal"])}</p></div></div>')
        if e.get('people'):
            self.out.append('<h3>ใครเกี่ยวข้องบ้าง</h3><ul>')
            self.out += [f'<li><strong>{self.t(x["who"])}</strong> {self.t(x["does"])}</li>' for x in e['people']]
            self.out.append('</ul>')

        self.section('parts', 'เราต้องทำอะไรบ้าง', 'ต้องทำอะไร')
        self.out.append('<div class="rows">')
        for part in e['parts']:
            how = f'<details><summary>มุมเทคนิค</summary><p>{self.t(part["how"])}</p></details>'
            needs = ''.join(self.requirement(rows[r]) for r in part['requirements'])
            self.out.append(f'<div><div class="head"><h3>{self.t(part["name"])}</h3>{self.level(part["difficulty"])}</div>'
                            f'<p>{self.t(part["does"])}</p><p class="quiet">{self.t(part["difficulty_why"])}</p>{how}'
                            f'<details><summary>ข้อกำหนด {len(part["requirements"])} ข้อ และที่มาในเอกสาร</summary>'
                            f'<ul>{needs}</ul></details></div>')
        self.out.append('</div>')
        if e.get('milestones'):
            self.out.append('<h3 style="margin-top:2rem">ส่งงานเมื่อไร</h3><ol class="time">')
            self.out += [f'<li><strong>{self.t(m["when"])} {self.refs(m["refs"])}</strong>{self.t(m["what"])}{self.small(m.get("note"))}</li>'
                         for m in e['milestones']]
            self.out.append('</ol>')

        self.section('works', 'ระบบทำงานอย่างไร', 'ทำงานอย่างไร')
        for number, flow in enumerate(e['flows'], 1):
            self.flow(flow, number)
        if e.get('map'):
            self.map(e['map'])

        self.section('not', 'อะไรไม่ต้องทำ', 'อะไรไม่ต้องทำ')
        outside = [r for r in brief['requirements'] if r['scope'] == 'out']
        unclear = [r for r in brief['requirements'] if r['scope'] == 'unclear']
        if outside:
            self.out.append(f'<ul>{"".join(self.requirement(r) for r in outside)}</ul>')
        else:
            self.p('เอกสารไม่ได้เขียนว่าอะไรอยู่นอกขอบเขต ควรตกลงกับลูกค้าเป็นลายลักษณ์อักษร')
        if unclear:
            self.out.append(f'<h3 style="margin-top:1rem">ยังไม่ชัดว่าต้องทำไหม</h3><ul>'
                            f'{"".join(self.requirement(r) for r in unclear)}</ul>')

        self.section('hidden', 'มีอะไรซ่อนอยู่', 'อะไรซ่อนอยู่')
        self.out.append('<div class="rows">')
        self.out += [f'<div><h3>{self.t(x["text"])} {self.refs(x["refs"])}</h3>'
                     f'<p>{self.t(x["why"])}</p><p><strong>ทำต่อ:</strong> {self.t(x["do"])}</p></div>' for x in e.get('hidden') or []]
        self.out.append('</div>')

        named = {r for x in e.get('hidden') or [] for r in x['refs']}
        rest = [g for g in brief['gaps'] if g['id'] not in named]
        if rest:
            self.out.append(f'<details><summary>เรื่องอื่นที่เอกสารไม่พูดถึง {len(rest)} ข้อ</summary><ul>')
            self.out += [f'<li><span class="ref">{g["id"]}</span> {self.t(g["text"])} (ดู {self.refs([g["handling"]])})</li>' for g in rest]
            self.out.append('</ul></details>')

        self.section('ask', 'ต้องถามอะไรลูกค้า', 'ถามอะไรลูกค้า')
        self.questions()

        shown = {q.get('assumption') for q in brief['questions'] if q['status'] == 'assumed'}
        rest = [s for s in brief['assumptions'] if s['id'] not in shown and not s.get('confirm')]
        if brief['assumptions']:
            self.section('assume', 'เราถือว่าอะไรจริงไปก่อน', 'เราเดาอะไรไว้')
            if rest:
                self.p('เอกสารไม่ได้บอกเรื่องเหล่านี้ เราเลือกคำตอบที่น่าจะใช่ไปก่อน ถ้าข้อไหนผิด งานจะเปลี่ยนตามที่เขียนไว้')
            self.out.append('<ul>')
            self.out += [f'<li><span class="ref">{s["id"]}</span> {self.t(s["text"])}{self.small(s["if_wrong"], "ถ้าผิด: ")}</li>'
                         for s in rest]
            self.out.append('</ul>')
            if len(rest) < len(brief['assumptions']):
                self.p(f'อีก {len(brief["assumptions"]) - len(rest)} ข้ออยู่ในคำถามและเรื่องที่ขอให้ลูกค้ายืนยันด้านบน', 'quiet')

        self.section('before', 'เคยมีใครทำไหม', 'มีใครทำแล้ว')
        for key, title in (('ours', 'งานของทีมเราที่ใช้ต่อได้'), ('examples', 'คนอื่นที่เคยทำ')):
            if e.get(key):
                self.out.append(f'<h3 style="margin-top:1.5rem">{title}</h3><div class="rows">')
                self.out += [f'<div><h3>{self.t(x["name"])}</h3><p>{self.t(x["did"])}{self.cites(x["claims"])}</p>'
                             f'<p><strong>เอามาใช้ได้:</strong> {self.t(x["lesson"])}</p></div>' for x in e[key]]
                self.out.append('</div>')
        looked = [k for k in brief['research'] if k['result'] != 'answered']
        self.out += [f'<p class="quiet">{self.t(k["question"])} '
                     f'{"ค้นแล้วไม่เจอ" if k["result"] == "not_found" else "ไม่ได้ค้น"}: {self.t(k["note"])}</p>' for k in looked]
        away = [f'{g["place"]} ({g["why"]})' for k in brief['research'] for g in k.get('not_searched') or []]
        if away:
            self.p(f'ที่ที่ยังไม่ได้ค้น อาจมีงานเก่าอยู่อีก: {", ".join(away)}')
        if not e.get('examples') and not e.get('ours') and not looked:
            self.p(WAITING.get(brief['readiness'], 'ไม่เจอตัวอย่างที่ใกล้เคียง'))

        self.section('build', 'ควรพัฒนาอย่างไร', 'ใช้อะไรทำ')
        self.development()

        self.section('hard', 'ยากแค่ไหน ควรลองอะไรก่อน', 'ยากแค่ไหน')
        self.p(e['difficulty'])
        worst = [p['name'] for p in e['parts'] if p['difficulty'] == 'hard']
        if worst:
            self.p(f'ส่วนที่ยากที่สุด: {", ".join(worst)}')
        if brief.get('recommendation'):
            self.out.append(f'<div class="story"><h3>ลองก่อนลงแรงทั้งหมด</h3>'
                            f'<p>{self.t(brief["recommendation"]["risk_first"])}</p></div>')

        self.section('terms', 'ศัพท์ที่เจอในงานนี้', 'ศัพท์')
        self.out.append('<dl class="terms">')
        self.seen = set(range(len(self.terms)))  # no links from the glossary to itself
        self.out += [f'<dt id="term-{n}">{html.escape(x["term"])}</dt><dd>{html.escape(x["means"])}'
                     f'{self.small(x.get("here"), "ในงานนี้: ")}</dd>' for n, x in enumerate(e.get('terms') or [])]
        self.out.append('</dl>')

        self.section('source', 'ที่มาของหน้านี้', 'ที่มา')
        self.out.append('<ul>')
        self.out += [f'<li>{s["id"]} {html.escape(self.names[s["id"]])} ' + ' '.join(
            f'ไม่ระบุ{label}{html.escape(s[key][7:])}' if s[key].startswith('unknown') else f'{label} {html.escape(s[key])}'
            for key, label in (('revision', 'ฉบับ'), ('date', 'วันที่'))) + '</li>' for s in brief['sources']]
        self.out += [f'<li><strong>อ่านไม่ได้:</strong> {html.escape(self.place(u))} {self.t(u["note"])}</li>'
                     for u in brief['unread']]
        review = REVIEW.get((brief.get('review') or {}).get('kind'))
        self.out.append(f'<li>{review or "ยังไม่ได้ตรวจทาน"}</li></ul>'
                        '<p>อยากเข้าใจข้อไหนลึกกว่านี้ พิมพ์ในแชทได้เลย เช่น "อธิบาย R5" หรือ "ทำไมต้องถาม Q2" '
                        'รายละเอียดครบทุกข้ออยู่ใน BRIEF.md</p></section>')

        stamp, meaning = STATE[brief['readiness']]
        ask = sum(q['status'] != 'answered' for q in brief['questions']) + sum(bool(s.get('confirm')) for s in brief['assumptions'])
        # A reader takes the state for a yes to the project, so it also says what is still open.
        when = Counter(' '.join(q['by'].split()) for q in brief['questions'] if q['status'] != 'answered' and q.get('by'))
        meaning += f' ยังต้องถามลูกค้า {ask} เรื่อง' if ask else ''
        meaning += f' ({", ".join(f"{n} เรื่อง{html.escape(by)}" for by, n in when.items())})' if when else ''
        meaning += f' ยังไม่ได้ค้น {len(away)} ที่' if away else ''
        facts = ''.join(f'<div><dt>{html.escape(f["label"])}</dt><dd>{html.escape(f["value"])} {self.refs(f["refs"])}</dd></div>'
                        for f in e.get('facts') or [])
        title = html.escape(' '.join(brief['title'].split()))
        body = '\n'.join(self.out).replace('</section>', '</header>', 1)
        used = set(re.findall(r'(?<![A-Za-z0-9])([A-Z])\d+(?![A-Za-z0-9])', visible(body)))
        codes = ', '.join(f'{k} {v}' for k, v in CODES.items() if k in used)
        head = (f'<header><h1>{title}</h1><div class="state"><span class="stamp">{stamp}</span>'
                f'<span class="quiet">{meaning}{f" {review}" if review else ""}</span></div><dl class="facts">{facts}</dl>'
                f'<nav class="toc" aria-label="หัวข้อ">{"".join(self.toc)}</nav>'
                f'<p class="quiet">รหัสเล็ก ๆ บอกที่มา ชี้หรือแตะเพื่ออ่าน: {codes}</p>')
        return ('<!doctype html>\n<html lang="th"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light dark">'
                f'<title>{title}</title><style>{STYLE}</style></head><body><div class="ov">\n{head}\n{body}\n</div>'
                f'<script>{SCRIPT}</script></body></html>\n')


def render(brief, inventory):
    return Page(brief, inventory).render()
