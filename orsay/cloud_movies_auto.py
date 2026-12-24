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
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        return None
opener=urllib.request.build_opener(NoRedirect())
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
        with opener.open(req,timeout=timeout) as r:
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
                with opener.open(urllib.request.Request(u,data=data,headers={"Content-Type":"application/x-www-form-urlencoded"}),timeout=40) as r:return json.load(r)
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
        with opener.open(req,timeout=60) as r:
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

# Atualização seletiva de filmes - preservação do catálogo publicado.
# Nenhum vídeo, link de reprodução ou credencial é salvo.
import copy, hmac
MOVIES=("get_vod_streams","get_vod_categories")
REQUIRED=("get_live_streams","get_live_categories","get_series","get_series_categories")
MAX_SNAPSHOT=16*1024*1024
MAX_GENERATIONS=16
def _etag(auth,path,body=None,etag=None):
    url=DB+"/"+path+".json?auth="+urllib.parse.quote(auth.get(),safe="")
    headers={"Content-Type":"application/json","Cache-Control":"no-cache","X-Firebase-ETag":"true"}
    if etag is not None: headers["If-Match"]=etag
    req=urllib.request.Request(url,data=None if body is None else encode(body),headers=headers,method="GET" if body is None else "PUT")
    def request():
        with opener.open(req,timeout=100) as r:
            raw=r.read(MAX_SNAPSHOT+1)
            if len(raw)>MAX_SNAPSHOT: raise RuntimeError("Catalogo maior que o limite de seguranca; nenhuma publicacao.")
            return json.loads(raw),r.headers.get("ETag")
    try:
        return retry_call("Leitura Firebase",request) if body is None else request()
    except urllib.error.HTTPError as exc:
        raise RuntimeError("Firebase HTTP "+str(exc.code)+(" | catalogo mudou; operacao cancelada." if exc.code==412 else "")) from None
    except (urllib.error.URLError,OSError,HTTPException,ValueError):
        raise RuntimeError("Comunicacao Firebase interrompida; nao repetir publicacao sem conferir.") from None

def _rows(snapshot,manifest,action):
    spec=manifest["catalogs"][action]
    if not isinstance(spec,dict) or not isinstance(spec.get("pages"),int) or not isinstance(spec.get("count"),int) or not (0<=spec["pages"]<=2000) or not (0<=spec["count"]<=500000):
        raise RuntimeError("Manifesto invalido: "+action)
    node=snapshot.get(action,{})
    if not isinstance(node,dict):raise RuntimeError("Catalogo invalido: "+action)
    rows=[]
    for i in range(spec["pages"]):
        page=node.get("p"+str(i).zfill(6),{})
        values=page.get("rows") if isinstance(page,dict) else None
        if not isinstance(values,list) or not values or len(values)>PAGE:raise RuntimeError("Pagina ausente/invalida: "+action)
        rows.extend(values)
    if len(rows)!=spec["count"] or spec["pages"]!=(len(rows)+PAGE-1)//PAGE:raise RuntimeError("Contagem inconsistente: "+action)
    return rows

def _unique(rows,key):
    out={}
    for row in rows:
        if not isinstance(row,dict) or not ident(row.get(key)): raise RuntimeError("ID invalido: "+key)
        rid=str(row[key])
        if rid in out and out[rid]!=row:raise RuntimeError("ID duplicado com dados diferentes: "+key)
        out.setdefault(rid,row)
    return list(out.values())

def _page(rows):
    return {"p"+str(i//PAGE).zfill(6):{"rows":rows[i:i+PAGE]} for i in range(0,len(rows),PAGE)}

def _stage_plan(m,old,vod,cats):
    if m.get("schema")!=1 or not re.fullmatch(r"g[0-9a-f]{20}",str(m.get("generation",""))) or not isinstance(old,dict) or not isinstance(m.get("catalogs"),dict):
        raise RuntimeError("Banco nao corresponde ao catalogo Samsung.")
    if set(m["catalogs"]) != set(MOVIES+REQUIRED):raise RuntimeError("Esquema inesperado; nenhuma alteracao.")
    for a in MOVIES+REQUIRED:_rows(old,m,a)
    for node,countkey in (("get_series_info","seriesReady"),("get_short_epg","epgReady")):
        if not isinstance(m.get(countkey),int) or len(old.get(node,{}))!=m[countkey]:
            raise RuntimeError("Detalhes anteriores inconsistentes; nenhuma alteracao.")
    vod=_unique(vod,"stream_id");cats=_unique(cats,"category_id")
    if not vod or not cats:raise RuntimeError("Fornecedor retornou filmes/categorias vazios; catalogo preservado.")
    for a,rows in zip(MOVIES,(vod,cats)):
        if len(rows)*5 < m["catalogs"][a]["count"]*4:
            raise RuntimeError("Reducao maior que 20% em "+a+"; verificar fornecedor antes de publicar.")
    if vod==_rows(old,m,MOVIES[0]) and cats==_rows(old,m,MOVIES[1]):return None,None
    new=copy.deepcopy(old)
    new[MOVIES[0]],new[MOVIES[1]]=_page(vod),_page(cats)
    manifest=copy.deepcopy(m)
    for a,rows in zip(MOVIES,(vod,cats)):
        manifest["catalogs"][a]={"count":len(rows),"pages":len(new[a])}
    if len(encode(new))>MAX_SNAPSHOT:raise RuntimeError("Catalogo excede limite de seguranca.")
    if any(not re.fullmatch(r"[A-Za-z0-9_]+",k) or not isinstance(v,dict) or not v for k,v in new.items()):
        raise RuntimeError("Formato inesperado em colecao; nenhuma escrita.")
    return manifest,new

def _batches(node):
    batch={};n=2
    for k,v in node.items():
        if not isinstance(k,str) or re.search(r"[.#$\[\]/]",k):raise RuntimeError("Chave invalida.")
        length=len(encode({k:v}))+1
        if length>4*1024*1024:raise RuntimeError("Registro individual excede limite.")
        if batch and n+length>4*1024*1024:
            yield batch;batch={};n=2
        batch[k]=v;n+=length
    if batch:yield batch

def _update(read,write,commit,provider,report):
    m,etag=read("catalog/current")
    if not isinstance(m,dict) or not etag:raise RuntimeError("Manifesto publicado/ETag indisponivel.")
    generation=m.get("generation","")
    if not re.fullmatch(r"g[0-9a-f]{20}",str(generation)):raise RuntimeError("Geracao invalida.")
    root="catalog/versions/"+generation
    old,oldetag=read(root)
    if not oldetag:raise RuntimeError("ETag da geracao indisponivel.")
    report("Catalogo atual: "+str(m.get("catalogs",{}).get(MOVIES[0],{}).get("count","?"))+" filmes.")
    vod=provider(MOVIES[0]);cats=provider(MOVIES[1])
    new_manifest,new=_stage_plan(m,old,vod,cats)
    if new is None:
        report("Filmes e categorias ja estao iguais ao fornecedor. Nenhuma escrita.")
        return True
    # Validate all batches BEFORE any staging.
    for node in new.values():
        for _ in _batches(node):pass
    gen="g"+secrets.token_hex(10)
    dest="catalog/versions/"+gen
    new_manifest["generation"]=gen
    new_manifest["updated"]=int(time.time()*1000)
    report("Preparando "+str(new_manifest["catalogs"][MOVIES[0]]["count"])+" filmes; canais e series ficam identicos.")
    for action,node in new.items():
        for batch in _batches(node):write(dest+"/"+action,batch)
        report("Copia validavel: "+action)
    staged,_=read(dest)
    if staged!=new:raise RuntimeError("Conferencia da copia falhou; catalogo anterior continua ativo.")
    _,latest_oldetag=read(root)
    if latest_oldetag!=oldetag:raise RuntimeError("Catalogo anterior mudou; publicacao cancelada.")
    report("Canais, series, episodios e guia conferidos. Publicando somente o novo manifesto...")
    try:
        commit("catalog/current",new_manifest,etag)
    except Exception:
        check,_=read("catalog/current")
        if check!=new_manifest:raise RuntimeError("Publicacao nao confirmada; nao repita automaticamente.") from None
    check,_=read("catalog/current")
    if check!=new_manifest:raise RuntimeError("Manifesto final nao confirmado.")
    report("PUBLICADO E CONFERIDO: "+str(new_manifest["catalogs"][MOVIES[0]]["count"])+" filmes. Nenhum app ou regra foi alterado.")
    return True

def run_movies(args,fields=None,report=None):
    RETRY_LOCAL.report=report
    def log(msg):
        print(msg,flush=True)
        if report:report(msg)
    if not fields:raise RuntimeError("Use o formulario local --web; senhas nunca no chat.")
    server=fields["server"].strip().rstrip("/")
    user=fields["user"].strip();password=fields["iptv_password"]
    parsed=urllib.parse.urlsplit(server)
    if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password or parsed.path not in ("","/") or parsed.query or parsed.fragment:
        raise RuntimeError("Servidor original deve ser HTTPS, sem credenciais ou caminho embutido.")
    expected_uid=fields.get("firebase_uid","")
    if not re.fullmatch(r"[A-Za-z0-9_-]{10,128}",expected_uid): raise RuntimeError("UID autorizado ausente.")
    if not fields["firebase_password"] or not password:raise RuntimeError("Preencha as duas senhas.")
    os.environ["THI_UID"]=expected_uid
    auth=Auth(fields)
    log("Autenticacao confirmada. Consultando somente metadados dos filmes.")
    def provider(action):
        if action not in MOVIES:raise RuntimeError("Acao fora do escopo.")
        url=server+"/player_api.php?"+urllib.parse.urlencode({"username":user,"password":password,"action":action})
        return clean(action,http(url),(user,password))
    return _update(lambda p:_etag(auth,p),_guarded_writer(auth,log),lambda p,v,e:_etag(auth,p,v,e),provider,log)


def selective_self_test():
    counts={"get_live_streams":[{"stream_id":"1","name":"Canal","category_id":"2","container_extension":"ts"}],
            "get_live_categories":[{"category_id":"2","category_name":"TV"}],
            "get_vod_streams":[{"stream_id":"10","name":"Filme antigo","category_id":"3","container_extension":"mp4"}],
            "get_vod_categories":[{"category_id":"3","category_name":"Filmes"}],
            "get_series":[{"series_id":"5","name":"Serie","category_id":"4"}],
            "get_series_categories":[{"category_id":"4","category_name":"Series"}]}
    gen="g"+"1"*20
    old={a:_page(v) for a,v in counts.items()}
    old["get_series_info"]={"i5":{"episodes":{"1":[{"id":"50","title":"Episodio","episode_num":"1","container_extension":"mp4"}]}}}
    old["get_short_epg"]={"i1":{"empty":True}}
    m={"schema":1,"generation":gen,"catalogs":{a:{"count":len(v),"pages":1} for a,v in counts.items()},"updated":123,"seriesReady":1,"epgReady":1,"seriesPending":0,"epgPending":0,"complete":True}
    new_vod=[{"stream_id":"10","name":"Filme atual","category_id":"3","container_extension":"mp4"},{"stream_id":"11","name":"Novo filme","category_id":"3","container_extension":"mp4"}]
    original_root="catalog/versions/"+gen
    class Fake:
        def __init__(self):
            self.m=copy.deepcopy(m);self.source=copy.deepcopy(old);self.stage={};self.writes=[];self.actions=[];self.commit_attempts=0;self.vod=new_vod;self.fail=None
        def read(self,path):
            if path=="catalog/current":return copy.deepcopy(self.m),'"cur"'
            if path==original_root:return copy.deepcopy(self.source),'"old-changed"' if self.fail=="old" and self.writes else '"old"'
            if self.fail=="stage":return {},'"dest"'
            return copy.deepcopy(self.stage),'"dest"'
        def write(self,path,batch):
            assert not path.startswith(original_root) and path!="catalog/current"
            action=path.split("/")[-1];self.stage.setdefault(action,{}).update(copy.deepcopy(batch));self.writes.append(path)
        def commit(self,path,manifest,etag):
            assert path=="catalog/current" and etag=='"cur"'
            self.commit_attempts+=1
            if self.fail=="cas":raise RuntimeError("Firebase HTTP 412")
            self.m=copy.deepcopy(manifest)
            if self.fail=="lost":raise RuntimeError("Resposta perdida")
        def provider(self,a):
            assert a in MOVIES;self.actions.append(a)
            return copy.deepcopy(self.vod if a==MOVIES[0] else counts[MOVIES[1]])
        def execute(self):return _update(self.read,self.write,self.commit,self.provider,lambda _:None)
    f=Fake();assert f.execute() and f.m["generation"]!=gen
    assert f.actions==list(MOVIES) and f.commit_attempts==1 and f.source==old
    assert f.m["catalogs"][MOVIES[0]]["count"]==2
    assert all(f.stage[a]==old[a] for a in old if a not in MOVIES)
    assert all(f.m["catalogs"][a]==m["catalogs"][a] for a in REQUIRED)
    f=Fake();f.vod=counts[MOVIES[0]];assert f.execute() and not f.writes and not f.commit_attempts
    f=Fake();f.vod=[]
    try:f.execute();assert False
    except RuntimeError:assert not f.writes and f.m==m
    f=Fake();f.vod=[dict(new_vod[0]),dict(new_vod[0],name="conflito")]
    try:f.execute();assert False
    except RuntimeError:assert not f.writes and f.m==m
    for failure in ("stage","old","cas"):
        f=Fake();f.fail=failure
        try:f.execute();assert False
        except RuntimeError:assert f.m==m and f.source==old
    f=Fake();f.fail="lost";assert f.execute() and f.commit_attempts==1
    # No URLs, stream playback, credentials, or provider raw metadata survive normalizer.
    safe=clean("get_vod_streams",[{"stream_id":"22","name":"nome","category_id":"3","direct_source":"https://example.invalid/secret","password":"secret"}],("secret","user"))
    assert "http" not in json.dumps(safe) and "secret" not in json.dumps(safe)
    print("PASS: atualização de filmes, cópia exata de canais/séries/EPG, no-op, vazio, IDs conflitantes, stage inválido, concorrência, 412 e confirmação após timeout; 10 cenários locais, sem rede.")



# Fail closed: never auto-delete an old version or reuse a cache target.
# Limit staging to 16 complete generations total. Existing sizes and Spark plan
# must be verified in Firebase console before enabling automatic runs.
def guard_capacity(keys):
    if not isinstance(keys,dict) or not keys or any(not re.fullmatch(r"g[0-9a-f]{20}",k) or v is not True for k,v in keys.items()):
        raise RuntimeError("Lista de geracoes indisponivel ou inesperada; nenhuma gravacao.")
    if len(keys)>=MAX_GENERATIONS:
        raise RuntimeError("Limite preventivo de geracoes atingido. Nenhuma gravacao; revise armazenamento no Firebase.")
def _guarded_writer(auth,report):
    admitted=False
    def write(path,value):
        nonlocal admitted
        if not admitted:
            url=DB+"/catalog/versions.json?shallow=true&auth="+urllib.parse.quote(auth.get(),safe="")
            keys=http(url)
            guard_capacity(keys)
            report("Capacidade preventiva: "+str(len(keys))+" geracoes existentes; limite "+str(MAX_GENERATIONS)+".")
            admitted=True
        publish(auth,path,value,"PATCH")
    return write
def automatic_main():
    parser=argparse.ArgumentParser(description="Atualizacao automatica seletiva de filmes")
    parser.add_argument("--self-test",action="store_true")
    parser.add_argument("--actions",action="store_true")
    args=parser.parse_args()
    if args.self_test:
        selective_self_test()
        guard_capacity({"g"+"1"*20:True})
        for bad in ({}, {"unexpected":True}, {"g"+format(i,"020x"):True for i in range(MAX_GENERATIONS)}):
            try:guard_capacity(bad)
            except RuntimeError:continue
            raise AssertionError("Trava de capacidade falhou")
        print("PASS: 4 casos adicionais de capacidade; nenhuma rede.")
        return 0
    if not args.actions or os.environ.get("GITHUB_ACTIONS")!="true" or os.environ.get("GITHUB_REPOSITORY","").lower()!="tsvalencio-ia/iptv-" or os.environ.get("GITHUB_REF")!="refs/heads/main":
        print("Execucao permitida somente no workflow oficial.")
        return 2
    if os.environ.get("IPTV_MOVIES_ENABLED")!="yes" or os.environ.get("IPTV_SPARK_VERIFIED")!="yes":
        print("Automacao desativada: confirme Spark e ative manualmente.")
        return 2
    fields={k:os.environ.pop(v,"") for k,v in {"server":"IPTV_SERVER","user":"IPTV_USERNAME","iptv_password":"IPTV_PASSWORD","key":"FIREBASE_WEB_API_KEY","email":"FIREBASE_EMAIL","firebase_password":"FIREBASE_PASSWORD","firebase_uid":"FIREBASE_UID"}.items()}
    if not all(fields.values()):
        print("Secrets necessarios ausentes; nenhuma requisicao.")
        return 2
    try:
        run_movies(args,fields)
        return 0
    except Exception:
        # Do not print exception details, provider responses, URLs, tokens or stack traces
        # in public GitHub logs. Only known safe status messages above are emitted.
        print("Execucao interrompida; confira o manifesto e os limites antes de repetir.")
        return 1

if __name__=="__main__":
    sys.exit(automatic_main())
