#!/usr/bin/env python3
"""User-run import of authorized Xtream metadata to dedicated RTDB. No media or account secrets are uploaded."""
import argparse, base64, getpass, hashlib, json, os, re, secrets, sys, time
import urllib.request, urllib.parse, urllib.error
from pathlib import Path
DB="https://thiaguinho-iptv-default-rtdb.firebaseio.com"
ACTIONS=("get_live_streams","get_live_categories","get_vod_streams","get_vod_categories","get_series","get_series_categories")
PAGE=300
LIMIT=32*1024*1024
def encode(v):
    return json.dumps(v,ensure_ascii=True,separators=(",",":")).encode()
def http(url,body=None,method=None,timeout=40):
    req=urllib.request.Request(url,data=None if body is None else encode(body),method=method,headers={"Content-Type":"application/json","User-Agent":"thIAguinho-catalog/1.0"})
    try:
        with urllib.request.urlopen(req,timeout=timeout) as r:
            raw=r.read(LIMIT+1)
            if len(raw)>LIMIT: raise RuntimeError("Resposta excede limite")
            return json.loads(raw)
    except urllib.error.HTTPError as e:
        raise RuntimeError("HTTP "+str(e.code)) from None
    except (urllib.error.URLError,TimeoutError,ValueError) as e:
        raise RuntimeError("Falha de rede ou JSON") from None
def ident(v):
    s=str(v)
    return s if re.fullmatch(r"[0-9]{1,20}",s) else None
def title(v,private):
    s=str(v or "")[:500]
    if re.search(r"https?://|www\.|(?:username|password|token|auth)\s*=",s,re.I): return ""
    for secret in private:
        if secret and secret in s: return ""
    return "".join(c for c in s if ord(c)>=32)
def ext(v):
    s=str(v or "")
    return s.lower() if re.fullmatch(r"[A-Za-z0-9]{1,8}",s) else "mp4"
def clean(action,value,private):
    if action=="get_series_info":
        if not isinstance(value,dict) or not isinstance(value.get("episodes"),(dict,list)): raise RuntimeError("Episodios invalidos")
        groups=value["episodes"]; groups=groups.items() if isinstance(groups,dict) else enumerate(groups)
        out={}
        for season,rows in groups:
            if not isinstance(rows,list): continue
            for r in rows:
                if not isinstance(r,dict) or not ident(r.get("id")): continue
                sk=ident(r.get("season",season)) or ident(season)
                if not sk: continue
                out.setdefault(sk,[]).append({"id":ident(r["id"]),"title":title(r.get("title"),private),"episode_num":ident(r.get("episode_num")) or "0","container_extension":ext(r.get("container_extension"))})
        return {"episodes":out} if out else {"empty":True}
    if action=="get_short_epg":
        if not isinstance(value,dict) or not isinstance(value.get("epg_listings"),list): raise RuntimeError("Guia invalido")
        out=[]
        for r in value["epg_listings"][:12]:
            if not isinstance(r,dict): continue
            item={}
            for k in ("title","description"):
                s=str(r.get(k,""))
                try: s=base64.b64decode(s,validate=True).decode("utf-8")
                except Exception: pass
                item[k]=base64.b64encode(title(s,private).encode()).decode()
            for k in ("start_timestamp","stop_timestamp"):
                item[k]=ident(r.get(k)) or "0"
            out.append(item)
        return {"epg_listings":out} if out else {"empty":True}
    if not isinstance(value,list): raise RuntimeError("Catalogo invalido")
    out=[]
    for r in value:
        if not isinstance(r,dict): continue
        key="category_id" if action.endswith("categories") else "series_id" if action=="get_series" else "stream_id"
        rid=ident(r.get(key))
        if not rid: continue
        item={key:rid}
        if key=="category_id": item["category_name"]=title(r.get("category_name"),private)
        else:
            item.update(name=title(r.get("name") or r.get("title"),private) or rid,category_id=ident(r.get("category_id")) or "0")
            if key=="stream_id": item["container_extension"]=ext(r.get("container_extension"))
        out.append(item)
    if value and not out: raise RuntimeError("Nenhum registro valido")
    return out
class Auth:
    def __init__(self):
        self.key=input("Firebase Web API Key: ").strip()
        email=input("E-mail do usuario importador Firebase: ").strip()
        password=getpass.getpass("Senha Firebase (nao e a senha IPTV): ")
        result=http("https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key="+urllib.parse.quote(self.key,safe=""),{"email":email,"password":password,"returnSecureToken":True},"POST")
        self.token=result["idToken"]; self.refresh=result["refreshToken"]; self.until=time.monotonic()+int(result.get("expiresIn",3600))-120
    def get(self):
        if time.monotonic()>=self.until:
            # Secure Token endpoint accepts form-encoded grant.
            u="https://securetoken.googleapis.com/v1/token?key="+urllib.parse.quote(self.key,safe="")
            data=urllib.parse.urlencode({"grant_type":"refresh_token","refresh_token":self.refresh}).encode()
            try:
                with urllib.request.urlopen(urllib.request.Request(u,data=data,headers={"Content-Type":"application/x-www-form-urlencoded"}),timeout=40) as r: v=json.load(r)
            except Exception: raise RuntimeError("Falha ao renovar autenticacao Firebase") from None
            self.token=v["id_token"]; self.refresh=v["refresh_token"]; self.until=time.monotonic()+int(v.get("expires_in",3600))-120
        return self.token
def publish(auth,path,value,method="PUT"):
    # Firebase print=silent returns HTTP 204, so handle empty body explicitly.
    u=DB+"/"+path+".json?print=silent&auth="+urllib.parse.quote(auth.get(),safe="")
    req=urllib.request.Request(u,data=encode(value),method=method,headers={"Content-Type":"application/json"})
    try:
        with urllib.request.urlopen(req,timeout=60) as r:
            if r.status not in (200,204): raise RuntimeError("Firebase HTTP "+str(r.status))
    except urllib.error.HTTPError as e: raise RuntimeError("Firebase HTTP "+str(e.code)) from None
    except urllib.error.URLError: raise RuntimeError("Firebase sem resposta") from None
def run(args):
    server=input("Servidor Xtream (https://...): ").strip().rstrip("/")
    u=urllib.parse.urlsplit(server)
    if u.scheme!="https" or not u.hostname or u.username or u.password or u.query or u.fragment: raise RuntimeError("Use o endereco HTTPS autorizado do fornecedor")
    user=input("Usuario IPTV: ").strip(); password=getpass.getpass("Senha IPTV: ")
    if not user or not password: raise RuntimeError("Conta incompleta")
    private=(user,password)
    auth=Auth()
    generation="g"+secrets.token_hex(10)
    root="catalog/versions/"+generation
    fingerprint=hashlib.sha256((server+"\0"+user).encode()).hexdigest()
    checkpoint=Path.home()/".thi-iptv-cloud-progress.json"
    state=None
    if checkpoint.exists():
        try:
            old=json.loads(checkpoint.read_text())
            if old.get("fingerprint")==fingerprint and old.get("epg")==args.epg and re.fullmatch(r"g[0-9a-f]{20}",old.get("generation","")): state=old
        except Exception: pass
    def store():
        tmp=checkpoint.with_suffix(".tmp")
        fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
        with os.fdopen(fd,"w") as f: json.dump(state,f)
        os.replace(tmp,checkpoint)
    if state:
        generation=state["generation"];root="catalog/versions/"+generation
        print("Retomando importacao anterior.",flush=True)
    else:
        state={"fingerprint":fingerprint,"generation":generation,"epg":args.epg,"seriesDone":[],"epgDone":[]}
        store()
    def provider(action,**kw):
        params={"username":user,"password":password,"action":action};params.update(kw)
        return clean(action,http(server+"/player_api.php?"+urllib.parse.urlencode(params)),private)
    manifest={"schema":1,"generation":generation,"updated":0,"catalogs":{},"seriesReady":0,"epgReady":0}
    catalogs={}
    for action in ACTIONS:
        rows=provider(action)
        # Avoid replacing a working catalog with an unexpected empty main list.
        if action=="get_live_streams" and not rows: raise RuntimeError("Lista ao vivo vazia; publicacao interrompida")
        catalogs[action]=rows
        pages=(len(rows)+PAGE-1)//PAGE
        for i in range(pages): publish(auth,root+"/"+action+"/p"+str(i).zfill(6),{"rows":rows[i*PAGE:(i+1)*PAGE]})
        manifest["catalogs"][action]={"count":len(rows),"pages":pages}
        print(action+": "+str(len(rows))+" registros",flush=True)
    def details(action,ids,key,param):
        done=set(state[key]); ids=list(dict.fromkeys(ids)); batch={}
        def flush():
            if not batch: return
            publish(auth,root+"/"+action,batch,"PATCH")
            for k in batch:
                rid=k[1:];state[key].append(rid);done.add(rid)
            store();batch.clear()
            print(action+": "+str(len(set(ids)&done))+"/"+str(len(ids))+" gravados",flush=True)
        for i,rid in enumerate(ids,1):
            if rid in done: continue
            try:
                value=provider(action,**{param:rid,**({"limit":12} if action=="get_short_epg" else {})})
            except Exception:
                flush();raise
            batch["i"+rid]=value
            if len(batch)>=20 or len(encode(batch))>=4*1024*1024: flush()
            time.sleep(0.25)
        flush()
        return len(set(ids)&done)
    manifest["seriesReady"]=details("get_series_info",[r["series_id"] for r in catalogs["get_series"]],"seriesDone","series_id")
    if args.epg: manifest["epgReady"]=details("get_short_epg",[r["stream_id"] for r in catalogs["get_live_streams"]],"epgDone","stream_id")
    manifest["updated"]=int(time.time()*1000)
    publish(auth,"catalog/current",manifest)
    checkpoint.unlink(missing_ok=True)
    print("PUBLICADO: "+str(manifest["seriesReady"])+" series; "+str(manifest["epgReady"])+" canais com guia. A TV pode atualizar sem Termux.",flush=True)
def self_test():
    r=clean("get_vod_streams",[{"stream_id":1,"name":"Teste","category_id":2,"container_extension":"mkv","direct_source":"https://private/secret","password":"secret"}],("secret","user123"))
    assert r==[{"stream_id":"1","name":"Teste","category_id":"2","container_extension":"mkv"}]
    assert clean("get_series_info",{"episodes":{"1":[{"id":12,"title":"Pilot","episode_num":1,"container_extension":"mp4","direct_source":"secret"}]}},("secret",))=={"episodes":{"1":[{"id":"12","title":"Pilot","episode_num":"1","container_extension":"mp4"}]}}
    assert title("https://private/secret",("secret",))==""
    assert clean("get_series_info",{"episodes":{}},())=={"empty":True}
    assert clean("get_short_epg",{"epg_listings":[]},())=={"empty":True}
    print("OK: metadados permitidos, exclusao de URLs e credenciais, episodios e guia.")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--epg",action="store_true",help="Importar tambem guia curto por canal (opcional)")
    args=p.parse_args()
    try:
        if args.self_test:self_test()
        else:run(args)
    except KeyboardInterrupt: print("\nInterrompido; progresso local preservado.",file=sys.stderr);sys.exit(1)
    except Exception as e: print("Importacao interrompida: "+(str(e) if isinstance(e,RuntimeError) else type(e).__name__)+". Catalogo publicado anterior preservado.",file=sys.stderr);sys.exit(1)
