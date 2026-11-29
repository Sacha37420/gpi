"""Habillage des pages produites par assembler_documentation_html.py :
feuille de style (deux thèmes, encadrés typés, figures, sélecteur, étapes)
et script du sélecteur. Aucun calcul ici."""

CSS = """
:root{--bg:#f7f8fa;--card:#fff;--ink:#1c2430;--muted:#5b6775;--line:#dde3ea;
--accent:#1f4e79;--accent-soft:#e8f0f8;--accent-hover:#9db6cd;
--note:#1f4e79;--note-soft:#e8f0f8;--tip:#1e6b45;--tip-soft:#e7f4ed;--important:#5b3c88;--important-soft:#f1ecf8;
--warning:#8a5a00;--warning-soft:#fff6e0;--caution:#9b2226;--caution-soft:#fdeaea;
--mono:ui-monospace,"SFMono-Regular",Menlo,Consolas,monospace}
body.theme-vert{--bg:#f6f8f7;--accent:#1e6b45;--accent-soft:#e7f4ed;--accent-hover:#8fbfa5}
*{box-sizing:border-box}
[hidden]{display:none!important}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.62 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
a{color:var(--accent)}
.wrap{max-width:1080px;margin:0 auto;padding:0 20px 80px}
header.top{background:var(--accent);color:#fff;padding:34px 0 30px;margin-bottom:28px}
header.top .wrap{padding-bottom:0}
header.top h1{margin:0 0 6px;font-size:27px;letter-spacing:-.2px}
header.top h1 a{color:#fff;text-decoration:none;padding:0 3px 1px;border-radius:3px;
border-bottom:2px solid rgba(255,255,255,.45);transition:border-color .15s,background .15s}
header.top h1 a:hover{border-bottom-color:#fff;background:rgba(255,255,255,.14)}
header.top h1 a:focus-visible{outline:3px solid rgba(255,255,255,.85);outline-offset:3px}
header.top p{margin:0;opacity:.92}
#choix{background:var(--card);border:2px solid var(--accent);border-radius:11px;padding:22px 26px;margin:0 0 26px}
#choix h2{margin:0 0 6px;color:var(--ink)}
#choix .lede{color:var(--muted);margin:0 0 16px}
.opts{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px}
.opt{position:relative}
.opt input{position:absolute;opacity:0;width:0;height:0}
.opt label{display:block;height:100%;border:2px solid var(--line);border-radius:9px;padding:14px 16px 14px 44px;
cursor:pointer;position:relative;transition:border-color .15s,background .15s}
.opt label::before{content:"";position:absolute;left:15px;top:16px;width:18px;height:18px;
border:2px solid #b7c2cd;border-radius:4px;background:#fff}
.opt input[type=radio]+label::before{border-radius:50%}
.opt label:hover{border-color:var(--accent-hover)}
.opt input:focus-visible+label{outline:3px solid var(--accent-hover);outline-offset:2px}
.opt input:checked+label{border-color:var(--accent);background:var(--accent-soft)}
.opt input:checked+label::before{background:var(--accent);border-color:var(--accent)}
.opt input[type=checkbox]:checked+label::after{content:"";position:absolute;left:21px;top:19px;width:5px;height:10px;
border:solid #fff;border-width:0 2.5px 2.5px 0;transform:rotate(45deg)}
.opt input[type=radio]:checked+label::after{content:"";position:absolute;left:21px;top:22px;width:6px;height:6px;
border-radius:50%;background:#fff}
.opt .t{display:block;font-weight:650;margin-bottom:4px}
.opt .d{display:block;font-size:13.5px;color:var(--muted);line-height:1.45}
.opt .eff{display:block;font-size:12.5px;color:var(--muted);margin-top:8px}
.actions{margin-top:14px;display:flex;gap:14px;align-items:center;flex-wrap:wrap}
.actions button{background:none;border:1px solid var(--line);border-radius:6px;padding:6px 13px;
font:inherit;font-size:13.5px;color:var(--muted);cursor:pointer}
.actions button:hover{border-color:var(--accent-hover);color:var(--ink)}
#etat{font-size:13.5px;color:var(--muted)}
nav.sommaire{background:var(--card);border:1px solid var(--line);border-radius:9px;padding:16px 24px;margin:0 0 26px}
nav.sommaire h2{margin:0 0 6px;font-size:17px;color:var(--ink)}
nav.sommaire ul{margin:6px 0;padding-left:0;list-style:none;columns:2 300px;column-gap:36px}
nav.sommaire li{break-inside:avoid;margin:3px 0}
nav.sommaire p{margin:12px 0 0;font-size:14px;color:var(--muted)}
section.doc{background:var(--card);border:1px solid var(--line);border-radius:9px;padding:8px 28px 18px;margin:0 0 26px}
section.doc h1{font-size:24px;margin:20px 0 14px;padding-bottom:8px;border-bottom:2px solid var(--accent)}
h2{font-size:20px;margin:30px 0 10px;color:var(--accent)}
h3{font-size:17px;margin:24px 0 8px}
h4{font-size:15px;margin:18px 0 6px}
code{font-family:var(--mono);font-size:.9em;background:#eef1f5;padding:1px 5px;border-radius:3px}
pre{background:#1c2430;color:#e6edf3;padding:14px 16px;border-radius:7px;overflow-x:auto;
font-family:var(--mono);font-size:13px;line-height:1.5}
pre code{background:none;color:inherit;padding:0}
.scroll{overflow-x:auto;-webkit-overflow-scrolling:touch}
table{border-collapse:collapse;width:100%;margin:14px 0;font-size:14px;background:var(--card)}
th,td{border:1px solid var(--line);padding:7px 10px;text-align:left;vertical-align:top}
th{background:var(--accent-soft);font-weight:600}
tbody tr:nth-child(even){background:#fafbfc}
blockquote,.alerte{--c:var(--note);--c-soft:var(--note-soft);border-left:4px solid var(--c);background:var(--c-soft);
margin:14px 0;padding:10px 16px;border-radius:0 6px 6px 0}
blockquote>:first-child,.alerte>:first-child{margin-top:0}
blockquote>:last-child,.alerte>:last-child{margin-bottom:0}
.alerte-note{--c:var(--note);--c-soft:var(--note-soft)}
.alerte-tip{--c:var(--tip);--c-soft:var(--tip-soft)}
.alerte-important{--c:var(--important);--c-soft:var(--important-soft)}
.alerte-warning{--c:var(--warning);--c-soft:var(--warning-soft)}
.alerte-caution{--c:var(--caution);--c-soft:var(--caution-soft)}
p.alerte-titre{margin:0 0 4px;font-size:12.5px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;color:var(--c)}
figure{margin:18px 0;background:var(--card);border:1px solid var(--line);border-radius:9px;padding:10px}
figure img{display:block;width:100%;height:auto;border-radius:5px;border:1px solid var(--line)}
figcaption{font-size:13.5px;color:var(--muted);margin-top:9px;padding:0 4px}
img{max-width:100%}
hr{border:none;border-top:1px solid var(--line);margin:22px 0}
.badge{display:inline-block;background:var(--accent);color:#fff;border-radius:20px;padding:3px 12px;
font-size:12.5px;font-weight:600;margin:0 6px 12px 0}
ol.etapes{counter-reset:etape;list-style:none;padding-left:0;margin:14px 0}
ol.etapes>li{counter-increment:etape;position:relative;padding:8px 0 8px 44px;border-bottom:1px solid var(--line)}
ol.etapes>li:last-child{border-bottom:none}
ol.etapes>li::before{content:counter(etape);position:absolute;left:0;top:8px;width:28px;height:28px;border-radius:50%;
background:var(--accent);color:#fff;display:grid;place-items:center;font-size:14px;font-weight:650}
p.haut{margin:18px 0 0;text-align:right}
p.haut a{font-size:13px;color:var(--muted);text-decoration:none}
section.annexe>details>summary{cursor:pointer;font-size:20px;font-weight:650;padding:12px 0}
.annexe-label{display:inline-block;font-size:12px;font-weight:700;letter-spacing:.05em;text-transform:uppercase;
color:var(--muted);margin-right:10px}
footer{margin-top:40px;padding-top:18px;border-top:1px solid var(--line);color:var(--muted);font-size:13.5px}
@media (max-width:640px){
.wrap{padding:0 16px 60px}
section.doc{padding:4px 16px 14px}
header.top h1{font-size:22px}
#choix{padding:18px 16px}
}
@media print{
#choix,nav.sommaire,p.haut{display:none}
body{background:#fff}
header.top{background:none;color:var(--ink);padding:0}
header.top h1 a{color:inherit;border:none}
section.doc{border:none;padding:0;break-before:page}
figure,.alerte,blockquote,tr{break-inside:avoid}
}
"""

# Sélecteur : rien de coché, tout est affiché. Un lien vers une page masquée
# réaffiche tout ; un lien vers une annexe la déplie ; l'impression déplie tout.
SCRIPT = """
(function(){
  var cases=[].slice.call(document.querySelectorAll('#choix input'));
  var cibles=[].slice.call(document.querySelectorAll('[data-pour]'));
  var etat=document.getElementById('etat');
  function maj(){
    var on=cases.filter(function(c){return c.checked;}).map(function(c){return c.value;});
    var masquees=0;
    cibles.forEach(function(el){
      var cles=el.getAttribute('data-pour').split(' ');
      var visible=!on.length||cles.some(function(k){return on.indexOf(k)>=0;});
      el.hidden=!visible;
      if(!visible&&el.tagName==='SECTION'){masquees++;}
    });
    if(etat){
      etat.textContent=!on.length?'Rien de choisi : toutes les pages sont affichées.'
        :masquees===0?'Aucune page masquée.'
        :masquees===1?'1 page masquée.':masquees+' pages masquées.';
    }
  }
  function toutAfficher(){cases.forEach(function(c){c.checked=false;});maj();}
  cases.forEach(function(c){c.addEventListener('change',maj);});
  var tout=document.getElementById('tout');
  if(tout){tout.addEventListener('click',toutAfficher);}
  function suivre(){
    var id;
    try{id=decodeURIComponent(location.hash.slice(1));}catch(e){return;}
    var el=id&&document.getElementById(id);
    if(!el){return;}
    if(el.closest('[hidden]')){toutAfficher();}
    var d=el.closest('details');
    if(d){d.open=true;}
    el.scrollIntoView();
  }
  window.addEventListener('hashchange',suivre);
  window.addEventListener('beforeprint',function(){
    [].forEach.call(document.querySelectorAll('details'),function(d){d.open=true;});
  });
  maj();
  if(location.hash){suivre();}
})();
"""
