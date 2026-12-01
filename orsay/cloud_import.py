#!/usr/bin/env python3
"""User-run import of authorized Xtream metadata to dedicated RTDB. No media or account secrets are uploaded."""
import argparse, base64, getpass, hashlib, json, os, re, secrets, sys, time, html, threading, collections
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import urllib.request, urllib.parse, urllib.error
from pathlib import Path
import ssl, email.utils, random
from http.client import HTTPException
from datetime import datetime, timezone
DB="https://thiaguinho-iptv-default-rtdb.firebaseio.com"
ACTIONS=("get_live_streams","get_live_categories","get_vod_streams","get_vod_categories","get_series","get_series_categories")
PAGE=300
LIMIT=32*1024*1024
def encode(v):
    return json.dumps(v,ensure_ascii=True,separators=(",",":")).encode()
RETRY_LOCAL=threading.local()
RETRY_STATUS={408,429,500,502,503,504,520,521,522,523,524}
class RetryExhausted(RuntimeError):
    def __init__(self,label,code):
        self.label=label;self.code=code
        super().__init__(label+": "+code+" | limite temporario de tentativas")
def retry_notice(msg):
    print(msg,flush=True)
    report=getattr(RETRY_LOCAL,"report",None)
    if report:report(msg)
def transient(exc):
    if isinstance(exc,urllib.error.HTTPError): return exc.code in RETRY_STATUS
    reason=exc.reason if isinstance(exc,urllib.error.URLError) else exc
    if isinstance(reason,ssl.SSLCertVerificationError): return False
    return isinstance(exc,(urllib.error.URLError,OSError,HTTPException))
def retry_after(exc):
    if not isinstance(exc,urllib.error.HTTPError):return 0
    value=exc.headers.get("Retry-After","") if exc.headers else ""
    try:return max(0,int(value))
    except (ValueError,TypeError):
        try:return max(0,(email.utils.parsedate_to_datetime(value)-datetime.now(timezone.utc)).total_seconds())
        except (ValueError,TypeError,OverflowError):return 0
def retry_call(label,operation,sleep=time.sleep):
    for attempt in range(7):
        try:return operation()
        except (urllib.error.URLError,OSError,HTTPException) as exc:
            if not transient(exc):raise
            code="HTTP "+str(exc.code) if isinstance(exc,urllib.error.HTTPError) else type(exc).__name__
            requested=retry_after(exc)
            if attempt==6:
                if isinstance(exc,urllib.error.HTTPError):exc.close()
                # Respect explicit throttling and Retry-After; never resume early.
                if code=="HTTP 429" or requested>60:raise RuntimeError(label+": "+code+" | limite do servidor; importacao pausada") from None
                raise RetryExhausted(label,code) from None
            delay=max(min(60,2**(attempt+1))+random.uniform(0,0.5),requested)
            if delay>900:
                if isinstance(exc,urllib.error.HTTPError):exc.close()
                raise RuntimeError(label+": "+code+" | servidor solicitou espera prolongada; importacao pausada") from None
            if isinstance(exc,urllib.error.HTTPError):exc.close()
            retry_notice(label+": "+code+" | reconectando em "+str(round(delay))+"s ("+str(attempt+1)+"/6)")
            sleep(delay)
def http(url,body=None,method=None,timeout=40):
    req=urllib.request.Request(url,data=None if body is None else encode(body),method=method,headers={"Content-Type":"application/json","User-Agent":"thIAguinho-catalog/1.0"})
    label="Firebase Authentication" if url.startswith("https://identitytoolkit.googleapis.com/") else "Fornecedor"
    def request():
        with urllib.request.urlopen(req,timeout=timeout) as r:
            raw=r.read(LIMIT+1)
            if len(raw)>LIMIT: raise RuntimeError("Resposta excede limite")
            return json.loads(raw)
    try:
        return retry_call(label,request)
    except urllib.error.HTTPError as e:
        if url.startswith("https://identitytoolkit.googleapis.com/"):
            code=""
            try:
                code=str(json.loads(e.read(16384))["error"]["message"]).split(" : ")[0]
            except Exception: pass
            known={"INVALID_LOGIN_CREDENTIALS","INVALID_PASSWORD","EMAIL_NOT_FOUND","OPERATION_NOT_ALLOWED","API_KEY_INVALID","USER_DISABLED","TOO_MANY_ATTEMPTS_TRY_LATER","INVALID_EMAIL","MISSING_PASSWORD","PROJECT_NOT_FOUND"}
            raise RuntimeError("Firebase Authentication HTTP "+str(e.code)+(" - "+code if code in known else "")) from None
        raise RuntimeError("Fornecedor HTTP "+str(e.code)) from None
    except (urllib.error.URLError,OSError,HTTPException,ValueError) as e:
        raise RuntimeError(label+": "+type(e).__name__+" apos tentativas de conexao") from None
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
class InvalidDetail(RuntimeError):
    pass

def clean(action,value,private):
    if action=="get_series_info":
        if not isinstance(value,dict) or not isinstance(value.get("episodes"),(dict,list)): raise InvalidDetail("Episodios invalidos")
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
        if not isinstance(value,dict) or not isinstance(value.get("epg_listings"),list): raise InvalidDetail("Guia invalido")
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
    def __init__(self,fields=None):
        self.key=fields["key"].strip() if fields else input("Firebase Web API Key: ").strip()
        email=fields["email"].strip() if fields else input("E-mail do usuario importador Firebase: ").strip()
        password=fields["firebase_password"] if fields else getpass.getpass("Senha Firebase (nao e a senha IPTV): ")
        result=http("https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key="+urllib.parse.quote(self.key,safe=""),{"email":email,"password":password,"returnSecureToken":True},"POST")
        expected=os.environ.get("THI_UID","")
        if expected and result.get("localId")!=expected: raise RuntimeError("Firebase: UID diferente do importador autorizado")
        self.token=result["idToken"]; self.refresh=result["refreshToken"]; self.until=time.monotonic()+int(result.get("expiresIn",3600))-120
    def get(self):
        if time.monotonic()>=self.until:
            # Secure Token endpoint accepts form-encoded grant.
            u="https://securetoken.googleapis.com/v1/token?key="+urllib.parse.quote(self.key,safe="")
            data=urllib.parse.urlencode({"grant_type":"refresh_token","refresh_token":self.refresh}).encode()
            def renew():
                with urllib.request.urlopen(urllib.request.Request(u,data=data,headers={"Content-Type":"application/x-www-form-urlencoded"}),timeout=40) as r:return json.load(r)
            try:v=retry_call("Renovacao Firebase",renew)
            except RetryExhausted: raise
            except RuntimeError: raise
            except Exception: raise RuntimeError("Falha ao renovar autenticacao Firebase") from None
            self.token=v["id_token"]; self.refresh=v["refresh_token"]; self.until=time.monotonic()+int(v.get("expires_in",3600))-120
        return self.token
def publish(auth,path,value,method="PUT"):
    # Firebase print=silent returns HTTP 204, so handle empty body explicitly.
    payload=encode(value)
    def write_batch():
        u=DB+"/"+path+".json?print=silent&auth="+urllib.parse.quote(auth.get(),safe="")
        req=urllib.request.Request(u,data=payload,method=method,headers={"Content-Type":"application/json"})
        with urllib.request.urlopen(req,timeout=60) as r:
            if r.status not in (200,204): raise RuntimeError("Firebase HTTP "+str(r.status))
    try:retry_call("Gravacao Firebase",write_batch)
    except urllib.error.HTTPError as e: raise RuntimeError("Firebase HTTP "+str(e.code)) from None
    except (urllib.error.URLError,OSError,HTTPException) as e:raise RuntimeError("Gravacao Firebase: "+type(e).__name__+" apos tentativas") from None
def recover_run(operation,report=None,sleep=time.sleep):
    # Whole-operation recovery reuses credentials in RAM and the confirmed checkpoint.
    # A persistent outage is bounded; permanent authentication/permission errors stop.
    RETRY_LOCAL.report=report
    for cycle in range(4):
        try:return operation()
        except RetryExhausted as e:
            if cycle==3:raise
            delay=60*(2**cycle)
            retry_notice(str(e)+" | retomada automatica em "+str(delay)+"s ("+str(cycle+1)+"/3). Senhas mantidas nesta sessao.")
            sleep(delay)

def run(args,fields=None,report=None):
    RETRY_LOCAL.report=report
    def progress(message):
        print(message,flush=True)
        if report: report(message)
    server=(fields["server"] if fields else input("Servidor Xtream (https://...): ")).strip().rstrip("/")
    u=urllib.parse.urlsplit(server)
    if u.scheme!="https" or not u.hostname or u.username or u.password or u.query or u.fragment: raise RuntimeError("Use o endereco HTTPS autorizado do fornecedor")
    user=fields["user"].strip() if fields else input("Usuario IPTV: ").strip()
    password=fields["iptv_password"] if fields else getpass.getpass("Senha IPTV: ")
    if not user or not password: raise RuntimeError("Conta incompleta")
    private=(user,password)
    progress("Validando autenticacao Firebase...")
    auth=Auth(fields)
    progress("Firebase Authentication: OK. Consultando fornecedor...")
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
        progress("Retomando importacao anterior: "+str(len(state["seriesDone"]))+" series e "+str(len(state["epgDone"]))+" guias confirmados.")
    else:
        state={"fingerprint":fingerprint,"generation":generation,"epg":args.epg,"seriesDone":[],"epgDone":[]}
        store()
    def provider(action,**kw):
        params={"username":user,"password":password,"action":action};params.update(kw)
        return clean(action,http(server+"/player_api.php?"+urllib.parse.urlencode(params)),private)
    snapshot=state.get("catalogSnapshot")
    if snapshot:
        # Once a snapshot has been staged for publication, retry only missing details.
        # Never rewrite catalog pages of a generation that may already be visible.
        manifest=snapshot["manifest"].copy()
        if manifest.get("generation")!=generation or manifest.get("schema")!=1:
            raise RuntimeError("Checkpoint de catalogo inconsistente")
        series_ids=snapshot["seriesIds"]; epg_ids=snapshot["epgIds"]
        progress("Catalogos preservados; consultando apenas detalhes pendentes.")
    else:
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
            progress(action+": "+str(len(rows))+" registros")
        series_ids=list(dict.fromkeys(r["series_id"] for r in catalogs["get_series"]))
        epg_ids=list(dict.fromkeys(r["stream_id"] for r in catalogs["get_live_streams"])) if args.epg else []
        state["catalogSnapshot"]={"manifest":manifest.copy(),"seriesIds":series_ids,"epgIds":epg_ids}
        store()
    def details(action,ids,key,param):
        done=set(state[key]); ids=list(dict.fromkeys(ids)); batch={}
        def flush():
            if not batch: return
            publish(auth,root+"/"+action,batch,"PATCH")
            for k in batch:
                rid=k[1:];state[key].append(rid);done.add(rid)
            store();batch.clear()
            progress(action+": "+str(len(set(ids)&done))+"/"+str(len(ids))+" gravados")
        pending=[rid for rid in ids if rid not in done]
        for sweep in range(2):
            failed=[];invalid=[];consecutive=0;last_error=None
            for rid in pending:
                try:
                    value=provider(action,**{param:rid,**({"limit":12} if action=="get_short_epg" else {})})
                except InvalidDetail as e:
                    flush()
                    invalid.append(rid);consecutive=0
                    progress(action+" ID "+rid+": "+str(e)+" | pendente, sem inventar dados.")
                    time.sleep(0.25)
                    continue
                except RetryExhausted as e:
                    flush()
                    if e.label!="Fornecedor":raise
                    failed.append(rid);last_error=e;consecutive+=1
                    progress(action+" ID "+rid+": pendente; nova tentativa ao final.")
                    if consecutive>=3:raise e
                    continue
                except Exception:
                    flush();raise
                consecutive=0
                batch["i"+rid]=value
                if len(batch)>=20 or len(encode(batch))>=4*1024*1024: flush()
                time.sleep(0.25)
            flush()
            pending=failed+invalid
            if not pending:return len(set(ids)&done),[]
            if sweep==0:
                progress(action+": "+str(len(pending))+" pendentes; retomando em 60s.")
                time.sleep(60)
            elif failed:
                # Network outages still go through the bounded automatic recovery.
                raise last_error
        # Persistently malformed individual responses are not valid empty episodes.
        # Leave them absent so they can be recovered later; report the exact IDs.
        return len(set(ids)&done),pending
    manifest["seriesReady"],series_pending=details("get_series_info",series_ids,"seriesDone","series_id")
    if series_ids and not manifest["seriesReady"]:
        raise RuntimeError("Nenhuma serie validada; catalogo anterior preservado")
    manifest["epgReady"],epg_pending=details("get_short_epg",epg_ids,"epgDone","stream_id") if args.epg else (0,[])
    manifest["seriesPending"]=len(series_pending)
    manifest["epgPending"]=len(epg_pending)
    manifest["complete"]=not (series_pending or epg_pending)
    manifest["updated"]=int(time.time()*1000)
    # Keep the checkpoint before pointer publication, even if publication fails.
    state["catalogSnapshot"]["manifest"]=manifest.copy()
    store()
    publish(auth,"catalog/current",manifest)
    if manifest["complete"]:checkpoint.unlink(missing_ok=True)
    progress("PUBLICADO: "+str(manifest["seriesReady"])+" series; "+str(manifest["epgReady"])+" canais com guia. A TV pode atualizar sem Termux.")
    if not manifest["complete"]:
        progress("PUBLICADO COM PENDENCIAS: "+str(len(series_pending))+" series e "+str(len(epg_pending))+" guias. Progresso preservado para nova consulta.")
    return manifest["complete"]
def self_test():
    r=clean("get_vod_streams",[{"stream_id":1,"name":"Teste","category_id":2,"container_extension":"mkv","direct_source":"https://private/secret","password":"secret"}],("secret","user123"))
    assert r==[{"stream_id":"1","name":"Teste","category_id":"2","container_extension":"mkv"}]
    assert clean("get_series_info",{"episodes":{"1":[{"id":12,"title":"Pilot","episode_num":1,"container_extension":"mp4","direct_source":"secret"}]}},("secret",))=={"episodes":{"1":[{"id":"12","title":"Pilot","episode_num":"1","container_extension":"mp4"}]}}
    assert title("https://private/secret",("secret",))==""
    assert clean("get_series_info",{"episodes":{}},())=={"empty":True}
    assert clean("get_short_epg",{"epg_listings":[]},())=={"empty":True}
    attempts=[]
    delays=[]
    def dropped():
        attempts.append(1)
        if len(attempts)<3:raise ConnectionResetError("simulado")
        return "ok"
    assert retry_call("Teste simulado",dropped,delays.append)=="ok"
    assert len(attempts)==3 and len(delays)==2
    assert transient(urllib.error.HTTPError("https://example.invalid",503,"",{},None))
    assert not transient(urllib.error.HTTPError("https://example.invalid",403,"",{},None))
    assert not transient(urllib.error.URLError(ssl.SSLCertVerificationError("simulado")))
    assert transient(urllib.error.HTTPError("https://example.invalid",520,"",{},None))
    assert transient(urllib.error.HTTPError("https://example.invalid",524,"",{},None))
    calls=[];waits=[]
    def flaky520():
        calls.append(1)
        if len(calls)<3:raise urllib.error.HTTPError("https://example.invalid",520,"",{},None)
        return "ok"
    assert retry_call("Fornecedor",flaky520,waits.append)=="ok" and len(calls)==3
    calls.clear();waits.clear()
    def lost():
        calls.append(1)
        raise ConnectionResetError("simulado")
    try:retry_call("Gravacao Firebase",lost,waits.append)
    except RetryExhausted as e:assert e.label=="Gravacao Firebase" and len(calls)==7 and len(waits)==6
    else:raise AssertionError("deveria esgotar tentativas")
    calls.clear();waits.clear()
    def resume():
        calls.append(1)
        if len(calls)<3:raise RetryExhausted("Fornecedor","HTTP 520")
        return "retomado"
    assert recover_run(resume,sleep=waits.append)=="retomado" and waits==[60,120]
    calls.clear()
    def denied():
        calls.append(1);raise RuntimeError("Firebase HTTP 403")
    try:recover_run(denied,sleep=waits.append)
    except RuntimeError:assert len(calls)==1
    else:raise AssertionError("403 nao deve repetir")
    # Integration-style regression: existing checkpoint, malformed series and guide,
    # then recovery of only missing IDs without rewriting the visible catalog.
    import tempfile
    from unittest.mock import patch
    with tempfile.TemporaryDirectory() as folder:
        home=Path(folder)
        fields={"server":"https://provider.invalid","user":"demo","iptv_password":"fake"}
        gen="g"+"1"*20
        fingerprint=hashlib.sha256((fields["server"]+"\0"+fields["user"]).encode()).hexdigest()
        cp=home/".thi-iptv-cloud-progress.json"
        cp.write_text(json.dumps({"fingerprint":fingerprint,"generation":gen,"epg":True,"seriesDone":["1"],"epgDone":[]}))
        writes=[];calls=[];fixed=[False]
        def fake_http(url,*a,**kw):
            q=urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
            action=q["action"][0];calls.append(action)
            if action=="get_series":return [{"series_id":1,"name":"A"},{"series_id":2,"name":"B"}]
            if action=="get_live_streams":return [{"stream_id":3,"name":"C"}]
            if action=="get_series_info":
                assert q["series_id"]==["2"]
                return {"episodes":{"1":[{"id":22,"title":"Ep"}]}} if fixed[0] else {"episodes":None}
            if action=="get_short_epg":return {"epg_listings":[]} if fixed[0] else {}
            return []
        def fake_write(auth,path,value,method="PUT"):
            writes.append((path,json.loads(json.dumps(value)),method))
        with patch.object(Path,"home",return_value=home),patch(__name__+".Auth",return_value=object()),patch(__name__+".http",side_effect=fake_http),patch(__name__+".publish",side_effect=fake_write),patch.object(time,"sleep"):
            assert run(argparse.Namespace(epg=True),fields) is False
            m=writes[-1][1]
            assert writes[-1][0]=="catalog/current" and m["seriesReady"]==1 and m["seriesPending"]==1 and m["epgPending"]==1 and not m["complete"] and cp.exists()
            assert not any("/get_series_info" in path for path,_,_ in writes)
            fixed[0]=True;writes.clear();calls.clear()
            assert run(argparse.Namespace(epg=True),fields) is True
            assert calls==["get_series_info","get_short_epg"] and not cp.exists()
            assert writes[-1][1]["seriesReady"]==2 and writes[-1][1]["complete"]
            assert not any("/p000" in path for path,_,_ in writes)
    print("OK: metadados, reconexao, checkpoint, detalhes invalidos, publicacao parcial e recuperacao sem reescrever catalogos.")

def web_mode(port=8765):
    # Local-only: never expose the credentials page to the Wi-Fi network.
    host="127.0.0.1:"+str(port)
    origin="http://"+host
    csrf=secrets.token_urlsafe(32)
    lock=threading.Lock()
    state={"running":False,"result":"Pronto para iniciar","logs":collections.deque(maxlen=80)}
    defaults={k:os.environ.get("THI_"+k.upper(),"") for k in ("server","user","key","email")}
    names=("server","user","iptv_password","key","email","firebase_password")
    def report(msg):
        with lock: state["logs"].append(msg)
    def worker(fields,epg):
        try:
            complete=recover_run(lambda:run(argparse.Namespace(epg=epg),fields,report),report)
            result="Importacao concluida e publicada." if complete else "Catalogo publicado com pendencias identificadas. A TV pode atualizar."
        except Exception as e:
            result="Importacao interrompida: "+(str(e) if isinstance(e,RuntimeError) else type(e).__name__)
            print(result,flush=True)
        finally:
            fields.clear()
            with lock:
                state["result"]=result
                state["running"]=False
    def render():
        esc=lambda s:html.escape(s,quote=True)
        parts=[]
        for key,label,typ in (("server","Servidor Xtream (HTTPS)","url"),("user","Usuario IPTV","text"),("iptv_password","Senha IPTV","password"),("key","Chave Web API Firebase","text"),("email","E-mail Firebase Authentication","email"),("firebase_password","Senha Firebase (nao e a senha IPTV)","password")):
            parts.append('<label for="'+key+'">'+label+'</label><input id="'+key+'" name="'+key+'" type="'+typ+'" value="'+esc(defaults.get(key,""))+'" required autocomplete="off" autocapitalize="none" spellcheck="false">')
            if typ=="password":parts.append('<button type="button" class="small" onclick="toggle(\''+key+'\')">Mostrar / ocultar senha</button>')
        return """<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>thIAguinho IPTV | Firebase</title><style>*{box-sizing:border-box}body{margin:0;background:#101827;color:#e5eaf2;font:16px system-ui,Arial}main{max-width:580px;margin:auto;padding:20px}h1{color:#74dfae;font-size:26px}h2{font-size:20px}section{background:#192637;border:1px solid #35465a;padding:18px;border-radius:14px;margin:14px 0}label{display:block;margin-top:12px;font-weight:600}input:not([type=checkbox]),button{width:100%;padding:13px;font:16px Arial;border-radius:8px;border:1px solid #536479;margin:6px 0}input{background:#f8fafc;color:#111827}button{background:#74dfae;color:#12251e;font-weight:bold}button.small{background:#26394e;color:#fff;padding:8px;font-size:14px}button:disabled{opacity:.5}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px;line-height:1.5}#result{font-weight:bold;color:#a5edc9;overflow-wrap:anywhere}.hint{color:#b3c2d2;font-size:14px}progress{width:100%;height:12px}</style><main><h1>thIAguinho IPTV</h1><p>Importador Firebase 0.109-R3 | Reconexao e publicacao com pendencias | Somente neste celular</p><section><h2>Conta e importacao</h2><form id="form" method="post" action="/start" autocomplete="off"><input type="hidden" name="csrf" value=\""""+esc(csrf)+"""\">"""+''.join(parts)+"""<label><input type="checkbox" name="epg" checked> Importar tambem a programacao dos canais (EPG)</label><button id="start" type="submit">Salvar e iniciar importacao</button></form><p class="hint">Senhas somente em memoria durante a sessao. Nenhum video sera baixado. Nao precisa ligar a TV.</p></section><section><h2>Progresso</h2><div id="result">Consultando...</div><progress id="bar" hidden></progress><pre id="logs"></pre><p class="hint">Mantenha o Termux ativo. Falhas temporarias geram reconexao automatica, sem redigitar senhas. Se fechar o Termux, retome com a mesma conta e opcao de EPG.</p></section></main><script>
function toggle(id){var f=document.getElementById(id);f.type=f.type==='password'?'text':'password';}
async function refresh(){try{var r=await fetch('/status',{cache:'no-store'}),s=await r.json();document.getElementById('result').textContent=s.result;document.getElementById('logs').textContent=s.logs.join('\\n');document.getElementById('start').disabled=s.running;document.getElementById('bar').hidden=!s.running;}catch(e){document.getElementById('result').textContent='Termux sem resposta. Confira se esta aberto.';}}
document.getElementById('form').addEventListener('submit',async function(e){e.preventDefault();var f=this,b=document.getElementById('start');b.disabled=true;try{var data=new URLSearchParams(new FormData(f));var r=await fetch('/start',{method:'POST',body:data});var s=await r.json();if(!r.ok){document.getElementById('result').textContent=s.error;b.disabled=false;return;}for(var k of ['iptv_password','firebase_password']){var el=document.getElementById(k);el.value='';el.type='password';}await refresh();}catch(ex){b.disabled=false;document.getElementById('result').textContent='Falha ao enviar ao Termux.';}});
refresh();setInterval(refresh,1500);
</script></html>"""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def reply(self,code,body,mime):
            self.send_response(code)
            self.send_header("Content-Type",mime)
            self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("X-Frame-Options","DENY")
            self.send_header("X-Content-Type-Options","nosniff")
            self.end_headers()
            try:self.wfile.write(body)
            except (BrokenPipeError,ConnectionResetError):pass
        def json(self,code,value):
            self.reply(code,encode(value),"application/json; charset=utf-8")
        def allowed(self):
            return self.client_address[0]=="127.0.0.1" and self.headers.get("Host")==host
        def do_GET(self):
            if not self.allowed():return self.json(403,{"error":"Somente acesso local"})
            if self.path=="/":
                return self.reply(200,render().encode(),"text/html; charset=utf-8")
            if self.path=="/status":
                with lock:s={"running":state["running"],"result":state["result"],"logs":list(state["logs"])}
                return self.json(200,s)
            self.json(404,{"error":"Nao encontrado"})
        def do_POST(self):
            if not self.allowed() or self.headers.get("Origin")!=origin or self.path!="/start":return self.json(403,{"error":"Origem nao autorizada"})
            if self.headers.get("Content-Type","").split(";")[0]!="application/x-www-form-urlencoded":return self.json(415,{"error":"Formulario invalido"})
            try:
                n=int(self.headers.get("Content-Length","0"))
                if not 0<n<=16384:raise ValueError()
                f=urllib.parse.parse_qs(self.rfile.read(n).decode(),keep_blank_values=True,max_num_fields=15)
                if not secrets.compare_digest(f.get("csrf",[""])[0],csrf):return self.json(403,{"error":"Sessao expirada; recarregue a pagina"})
                fields={k:f[k][0] for k in names}
                if not all(fields.values()) or any(len(v)>4096 for v in fields.values()):raise ValueError()
            except (ValueError,KeyError,UnicodeError):return self.json(400,{"error":"Preencha todos os campos corretamente"})
            with lock:
                if state["running"]:return self.json(409,{"error":"Importacao ja em andamento"})
                state["running"]=True;state["result"]="Importando...";state["logs"].clear()
            threading.Thread(target=worker,args=(fields,f.get("epg",[""])[0]=="on"),daemon=True).start()
            self.json(200,{"ok":True})
    with ThreadingHTTPServer(("127.0.0.1",port),Handler) as server:
        print("Importador ativo: "+origin,flush=True)
        def open_browser():
            import shutil, subprocess
            command=shutil.which("termux-open-url")
            if not command:
                print("Abra no navegador: "+origin,flush=True)
                return
            try:
                result=subprocess.run([command,origin],timeout=15,check=False)
                if result.returncode: print("Abra no navegador: "+origin,flush=True)
            except (OSError,subprocess.TimeoutExpired):
                print("Abra no navegador: "+origin,flush=True)
        threading.Thread(target=open_browser,daemon=True).start()
        server.serve_forever()

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--self-test",action="store_true");p.add_argument("--epg",action="store_true",help="Importar tambem guia curto por canal (opcional)")
    p.add_argument("--web",action="store_true",help="Abrir formulario local no navegador");p.add_argument("--port",type=int,default=8765)
    args=p.parse_args()
    try:
        if args.self_test:self_test()
        elif args.web:web_mode(args.port)
        else:run(args)
    except KeyboardInterrupt: print("\nInterrompido; progresso local preservado.",file=sys.stderr);sys.exit(1)
    except Exception as e: print("Importacao interrompida: "+(str(e) if isinstance(e,RuntimeError) else type(e).__name__)+". Catalogo publicado anterior preservado.",file=sys.stderr);sys.exit(1)
