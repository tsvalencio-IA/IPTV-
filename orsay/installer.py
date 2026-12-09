#!/usr/bin/env python3
"""Local-only Orsay installation server; standard library, no external dependencies."""
import argparse
import html
import io
import ipaddress
import json
import os
import re
import secrets
import socket
import struct
import threading
import urllib.parse
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
import zipfile
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WIDGET = ROOT / "widget"
APP = "thIAguinhoIPTV.zip"
VERSION = "0.125"
PACKAGE = APP
ACTIONS = {"get_live_streams", "get_live_categories", "get_vod_streams",
           "get_vod_categories", "get_series", "get_series_categories", "get_series_info", "get_vod_info", "get_short_epg", "m3u"}
LIMIT = 32 * 1024 * 1024

def png_icon():
    def chunk(name, data):
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name+data)&0xffffffff)
    # Legacy widget: fixed-size, opaque RGB PNG with antialiased geometric artwork.
    def inside_round(x, y, a, b, w, h, r):
        u = max(a+r-x, 0, x-(a+w-r))
        v = max(b+r-y, 0, y-(b+h-r))
        return u*u+v*v <= r*r

    def draw(x,y):
        shade = max(0, 27-int((abs(x-35)+abs(y-20))*0.25))
        c = (8+shade//3, 18+shade//2, 32+shade)
        if inside_round(x,y,19,15,77,61,15):
            c = (19,68,77)
        if inside_round(x,y,23,19,69,53,12):
            c = (15,38,56)
            if x+y>118:
                c = (16,43,60)
        if 48<=x<=72 and abs(y-45.5)<=0.62*(72-x):
            c = (115,249,190) if y<46 else (67,218,181)
        if inside_round(x,y,39,81,37,5,2.4):
            c = (62,216,181)
        return c

    rows = []
    for y in range(95):
        row = bytearray()
        for x in range(115):
            px = [draw(x+dx,y+dy) for dx in (0.25,0.75) for dy in (0.25,0.75)]
            row.extend(sum(c[i] for c in px)//4 for i in range(3))
        rows.append(b"\x00"+bytes(row))
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",115,95,8,2,0,0,0))
            +chunk(b"IDAT",zlib.compress(b"".join(rows)))+chunk(b"IEND",b""))

def build(boot=None):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        def add(name, data):
            info=zipfile.ZipInfo(name, date_time=(2026,12,9,0,0,0))
            info.compress_type=zipfile.ZIP_DEFLATED
            z.writestr(info,data)
        for name in ("index.html", "config.xml", "widget.info", "app.js", "style.css"):
            add(name,(WIDGET/name).read_bytes())
        add("icon/icon.png",png_icon())
        add("bootstrap.js","var ORSAY_BOOT = "+json.dumps(boot or {},ensure_ascii=True)+";\n")
    return b.getvalue()

def manifest(ip, size, port=80, fresh=False):
    root=ET.Element("rsp",stat="ok")
    widget=ET.SubElement(ET.SubElement(root,"list"),"widget",id="ThiaguinhoIPTV")
    ET.SubElement(widget,"title").text="thIAguinho IPTV"
    ET.SubElement(widget,"compression",size=str(size),type="zip")
    ET.SubElement(widget,"description").text="Reprodutor IPTV pessoal para Samsung Orsay"
    ET.SubElement(widget,"download").text="http://"+ip+(":"+str(port) if port!=80 else "")+"/"+PACKAGE
    return b'<?xml version="1.0" encoding="UTF-8"?>\n'+ET.tostring(root,encoding="utf-8")

def local_ip():
    s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1",9))
        return s.getsockname()[0]
    finally:
        s.close()

def valid_url(value):
    if len(value)>4096 or any(ch.isspace() for ch in value):
        return False
    try:
        p=urllib.parse.urlsplit(value)
        return p.scheme in ("http","https") and bool(p.hostname) and not p.username and not p.password and not p.fragment and (p.port is None or 1<=p.port<=65535)
    except ValueError:
        return False

def account_from(form):
    get=lambda k:form.get(k,[""])[0].strip()
    c={"server":get("server").rstrip("/"),"user":get("user"),"pass":get("pass"),"m3u":get("m3u"),"format":get("format")}
    if c["format"] not in ("ts","m3u8"): c["format"]="ts"
    if len(c["user"])>512 or len(c["pass"])>512: raise ValueError()
    if c["m3u"]:
        if c["server"] or c["user"] or c["pass"]: raise ValueError("Use somente um metodo de conta")
        if not valid_url(c["m3u"]): raise ValueError()
    elif not valid_url(c["server"]) or urllib.parse.urlsplit(c["server"]).query or not c["user"] or not c["pass"]:
        raise ValueError()
    return c

def page(ip, token, port, message="", defaults=None):
    defaults=defaults or {}
    server_value=html.escape(defaults.get("server",""),quote=True)
    user_value=html.escape(defaults.get("user",""),quote=True)
    url="http://"+ip+(":"+str(port) if port!=80 else "")
    return ("""<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Instalador thIAguinho IPTV</title><style>body{margin:0;background:#111827;color:#edf2f7;font:17px Arial}main{max-width:520px;margin:auto;padding:22px}h1{color:#71e1a7;font-size:26px}label{display:block;margin-top:12px}input,select,button{box-sizing:border-box;width:100%;padding:12px;font:17px Arial;margin-top:5px;border-radius:7px;border:1px solid #65758a}button{background:#71e1a7;font-weight:bold}strong{color:#71e1a7}p{line-height:1.45}</style><main>
<h1>thIAguinho IPTV • Samsung Orsay 0.125</h1><p>IP para a televisão: <strong style="font-size:29px">"""+html.escape(ip)+"""</strong></p><p>Instalador revisado: servidor e usuario preenchidos quando informados no comando. Digite somente a senha IPTV para transferir a conta, se necessario. O catalogo Firebase ja publicado nao sera importado novamente.</p><p>1. Salve a conta, se precisar transferi-la. 2. Sincronize pelo IP acima na TV. 3. Abra o aplicativo e use Receber conta do celular somente se necessario. Use uma rede Wi-Fi privada.</p><p style="background:#263e34;padding:12px;border-radius:8px;font-weight:bold;color:#a4f4bf">"""+html.escape(message or "Preencha os dados ou confira o estado abaixo.")+"""</p>
<form method="POST" action="/setup"><input type="hidden" name="csrf" value=\""""+html.escape(token)+"""\">
<label>Servidor Xtream</label><input name="server" type="url" value=\""""+server_value+"""\" placeholder="https://servidor.exemplo" autocomplete="off">
<label>Usuário</label><input name="user" value=\""""+user_value+"""\" autocomplete="off" autocapitalize="none" spellcheck="false"><label>Senha IPTV</label><input id="iptvPass" name="pass" type="password" autocomplete="off"><button type="button" onclick="var p=document.getElementById('iptvPass');p.type=p.type==='password'?'text':'password'">Mostrar / ocultar senha</button>
<label>OU endereço M3U</label><input name="m3u" type="url" autocomplete="off">
<label>Formato ao vivo</label><select name="format"><option value="ts">MPEG-TS</option><option value="m3u8">HLS</option></select><button type="submit">Salvar conta temporariamente</button></form>
<p>A conta fica apenas na memória deste instalador. A transferência para a TV usa HTTP local (sem criptografia). A TV tenta salvar a conta localmente. Não feche o Termux antes de abrir e testar o aplicativo.</p>
<p>Se a lista não carregar diretamente, o celular pode auxiliar nas consultas enquanto este servidor estiver aberto. A reprodução continua direta na TV.</p>
<p>Servidor: """+html.escape(url)+"""</p></main></html>""").encode()

class State:
    def __init__(self,ip,port,tv_ip=None,fresh=False):
        self.ip=ip; self.port=port; self.tv_ip=tv_ip; self.lock=threading.Lock()
        self.defaults={}; self.token=secrets.token_urlsafe(32); self.csrf=secrets.token_urlsafe(32); self.account=None; self.paired=False; self.last=""
        origin="http://"+ip+(":"+str(port) if port!=80 else "")
        self.zip=build({"pair":origin+"/pair/"+self.token,"relay":origin+"/relay/"+self.token})
        self.xml=manifest(ip,len(self.zip),port,fresh)
    def allowed(self,ip):
        return ip==self.tv_ip and self.account is not None

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        # Never log request URLs, credentials or pairing tokens.
        pass
    def reply(self, code, body, mime="text/plain; charset=utf-8",cors=False):
        self.send_response(code)
        self.send_header("Content-Type",mime); self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        if cors: self.send_header("Access-Control-Allow-Origin","*")
        self.end_headers()
        if self.command!="HEAD":
            try:
                self.wfile.write(body)
                self.wfile.flush()
                return True
            except (BrokenPipeError,ConnectionResetError): return False
        return True
    def phone_reply(self,code,body,mime="text/plain; charset=utf-8"):
        q=urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        callback=q.get("callback",[""])[0]
        if callback:
            if not re.fullmatch(r"thiPhone[0-9]{1,12}",callback): return self.reply(400,b"Callback invalido")
            value=body.decode("utf-8",errors="replace")
            packet={"ok":code==200,"body":value if code==200 else None,"error":value if code!=200 else None}
            script=callback+"("+json.dumps(packet,ensure_ascii=True)+");"
            return self.reply(200,script.encode("ascii"),"application/javascript; charset=utf-8")
        return self.reply(code,body,mime,True)
    def private(self):
        return self.client_address[0]=="127.0.0.1"
    def do_HEAD(self):
        self.do_GET()
    def do_GET(self):
        st=self.server.state
        u=urllib.parse.urlsplit(self.path); path=u.path; peer=self.client_address[0]
        if path in ("/","/setup"):
            if not self.private(): return self.reply(403,b"Use o navegador do proprio celular.")
            return self.reply(200,page(st.ip,st.csrf,st.port,("Conta salva no celular; "+("TV recebeu a conta." if st.paired else "aguardando TV.") if st.account else "Pronto para instalar. A conta do celular ainda nao foi enviada.")+(" | "+st.last if st.last else ""),st.defaults),"text/html; charset=utf-8")
        if path=="/widgetlist.xml":
            sent=self.reply(200,st.xml,"text/xml; charset=utf-8")
            if peer!="127.0.0.1": print("Manifesto: "+("enviado" if sent else "transferencia interrompida"),flush=True)
            return
        if path in ("/"+APP,"/"+PACKAGE):
            with st.lock:
                if self.command=="GET" and peer!="127.0.0.1" and not st.tv_ip:
                    st.tv_ip=peer
                    print("TV solicitou o ZIP. IP vinculado:",peer,flush=True)
                if st.tv_ip and peer not in (st.tv_ip,"127.0.0.1"): return self.reply(403,b"TV diferente.")
            sent=self.reply(200,st.zip,"application/zip")
            if peer!="127.0.0.1" and self.command=="GET": print("ZIP "+VERSION+": "+("enviado ao socket" if sent else "transferencia interrompida")+" | "+str(len(st.zip))+" bytes",flush=True)
            return
        if path=="/pair/"+st.token and self.command=="GET":
            with st.lock:
                if not st.allowed(peer): return self.reply(404,b"Conta indisponivel",cors=True)
                if st.paired and not urllib.parse.parse_qs(u.query).get("callback"): return self.reply(409,b"Conta ja recebida; salve novamente no celular para repetir.",cors=True)
                body=json.dumps(st.account,ensure_ascii=True).encode()
                st.paired=True
            print("Conta enviada a TV vinculada.",flush=True)
            return self.phone_reply(200,body,"application/json; charset=utf-8")
        if path=="/relay/"+st.token and self.command=="GET":
            with st.lock:
                if not st.allowed(peer) or not st.paired: return self.reply(404,b"Conta indisponivel",cors=True)
                account=dict(st.account)
            q=urllib.parse.parse_qs(u.query); action=q.get("action",[""])[0]
            if action not in ACTIONS: return self.reply(400,b"Acao invalida",cors=True)
            try:
                if action=="m3u":
                    url=account["m3u"]
                    if not url: raise ValueError()
                else:
                    if account["m3u"]: raise ValueError()
                    params={"username":account["user"],"password":account["pass"],"action":action}
                    if action=="get_series_info":
                        sid=q.get("series_id",[""])[0]
                        if not re.fullmatch(r"[0-9]{1,20}",sid): raise ValueError()
                        params["series_id"]=sid
                    if action=="get_vod_info":
                        sid=q.get("vod_id",[""])[0]
                        if not re.fullmatch(r"[0-9]{1,20}",sid): raise ValueError()
                        params["vod_id"]=sid
                    if action=="get_short_epg":
                        sid=q.get("stream_id",[""])[0]
                        if not re.fullmatch(r"[0-9]{1,20}",sid): raise ValueError()
                        params["stream_id"]=sid; params["limit"]="4"
                    url=account["server"]+"/player_api.php?"+urllib.parse.urlencode(params)
                request=urllib.request.Request(url,headers={"User-Agent":"thiaguinho-orsay/0.113","Accept":"application/json, text/plain, */*"})
                with urllib.request.urlopen(request,timeout=25) as resp: body=resp.read(LIMIT+1)
                if len(body)>LIMIT: return self.reply(413,b"Catalogo muito grande",cors=True)
                if action!="m3u": body=compact_payload(action,body)
                st.last=action+": fornecedor HTTP 200"
                print(st.last,flush=True)
                return self.phone_reply(200,body,"text/plain; charset=utf-8" if action=="m3u" else "application/json; charset=utf-8")
            except urllib.error.HTTPError as e:
                st.last=action+": fornecedor HTTP "+str(e.code)
                print(st.last,flush=True)
                return self.phone_reply(502,st.last.encode())
            except Exception as e:
                st.last=action+": falha "+type(e).__name__
                print(st.last,flush=True)
                return self.phone_reply(502,st.last.encode())
        return self.reply(404,b"Nao encontrado")
    def do_POST(self):
        if not self.private() or self.path!="/setup": return self.reply(403,b"Proibido")
        st=self.server.state
        try:
            size=int(self.headers.get("Content-Length","0"))
            if not 0<size<=16384: raise ValueError()
            form=urllib.parse.parse_qs(self.rfile.read(size).decode("utf-8"),keep_blank_values=True)
            if not secrets.compare_digest(form.get("csrf",[""])[0],st.csrf): return self.reply(403,b"Token invalido")
            c=account_from(form)
        except (ValueError,UnicodeError): return self.reply(400,page(st.ip,st.csrf,st.port,"Dados inválidos. Confira os campos.",st.defaults),"text/html; charset=utf-8")
        with st.lock:
            st.account=c; st.paired=False; st.last=""; st.defaults={"server":c["server"],"user":c["user"]}
        return self.reply(200,page(st.ip,st.csrf,st.port,"Conta pronta. Sincronize e abra o aplicativo na TV.",st.defaults),"text/html; charset=utf-8")

def compact_payload(action,body):
    """Reduce metadata before crossing the legacy TV network connection."""
    value=json.loads(body)
    def fields(row,keys):
        return {k:row[k] for k in keys if k in row and isinstance(row[k],(str,int,float,bool,type(None)))}
    if action=="get_series_info":
        if not isinstance(value,dict) or not isinstance(value.get("episodes"),(dict,list)): raise ValueError("invalid episodes")
        groups=value["episodes"]
        if isinstance(groups,list): groups={str(i):rows for i,rows in enumerate(groups)}
        out={}
        for k,rows in groups.items():
            if not isinstance(rows,list): continue
            for r in rows:
                if not isinstance(r,dict) or not re.fullmatch(r"[0-9]{1,20}",str(r.get("id",""))): continue
                season=str(r.get("season",k))
                if not re.fullmatch(r"[0-9]{1,8}",season): season=str(k)
                out.setdefault(season,[]).append(fields(r,("id","title","episode_num","container_extension","direct_source")))
        result={"episodes":out}
    elif action=="get_vod_info":
        if not isinstance(value,dict) or not isinstance(value.get("movie_data"),dict): raise ValueError("invalid VOD")
        result={"movie_data":fields(value["movie_data"],("stream_id","container_extension","direct_source"))}
    elif action=="get_short_epg":
        if not isinstance(value,dict) or not isinstance(value.get("epg_listings"),list): raise ValueError("invalid EPG")
        result={"epg_listings":[fields(r,("title","description","start","end","start_timestamp","stop_timestamp")) for r in value["epg_listings"][:12] if isinstance(r,dict)]}
    else:
        if not isinstance(value,list): raise ValueError("invalid catalog")
        keys=("category_id","category_name") if action.endswith("_categories") else ("series_id","name","title","category_id") if action=="get_series" else ("stream_id","name","title","category_id","container_extension","stream_icon","direct_source")
        result=[fields(r,keys) for r in value if isinstance(r,dict)]
    return json.dumps(result,ensure_ascii=True,separators=(",",":")).encode()

def self_test():
    assert json.loads(compact_payload("get_series_info",b'{"episodes":{"1":[{"id":12,"title":"Pilot","season":1,"container_extension":"mp4","unused":"x"}]}}'))=={"episodes":{"1":[{"id":12,"title":"Pilot","container_extension":"mp4"}]}}
    assert json.loads(compact_payload("get_vod_streams",b'[{"stream_id":1,"name":"Demo","container_extension":"mkv","plot":"large"}]'))==[{"stream_id":1,"name":"Demo","container_extension":"mkv"}]
    data=build()
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert z.testzip() is None
        assert set(z.namelist())=={"index.html","config.xml","widget.info","app.js","style.css","icon/icon.png","bootstrap.js"}
        assert ET.fromstring(z.read("config.xml")).findtext("type")=="user"
        assert z.read("bootstrap.js")==b"var ORSAY_BOOT = {};\n"
        assert z.read("icon/icon.png").startswith(b"\x89PNG")
        assert z.read("index.html").isascii() and z.read("app.js").isascii()
    assert ET.fromstring(manifest("192.168.1.9",len(data))).find(".//compression").attrib["size"]==str(len(data))
    assert ET.fromstring(manifest("192.168.1.9",len(data))).find(".//download").text.endswith(PACKAGE)
    assert ET.fromstring(manifest("192.168.1.9",len(data),fresh=True)).find(".//widget").attrib["id"]=="ThiaguinhoIPTV"
    assert ET.fromstring(manifest("192.168.1.9",len(data))).find(".//title").text=="thIAguinho IPTV"
    assert ET.fromstring(manifest("192.168.1.9",len(data))).find(".//download").text=="http://192.168.1.9/thIAguinhoIPTV.zip"
    assert valid_url("https://example.com:443") and not valid_url("https://a:b@example.com")
    assert account_from({"server":["https://example.com"],"user":["demo"],"pass":["fake"]})["format"]=="ts"
    st=State("127.0.0.1",80,"127.0.0.1")
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler); server.state=st
    worker=threading.Thread(target=server.serve_forever,daemon=True); worker.start()
    origin="http://127.0.0.1:"+str(server.server_port)
    try:
        st.defaults={"server":"https://example.invalid","user":"demo&test"}
        form_page=urllib.request.urlopen(origin+"/setup").read().decode()
        assert 'name="server" type="url" value="https://example.invalid"' in form_page
        assert 'name="user" value="demo&amp;test"' in form_page
        assert 'name="pass" type="password" autocomplete="off"' in form_page
        assert "Mostrar / ocultar senha" in form_page
        assert urllib.request.urlopen(origin+"/widgetlist.xml").read()==st.xml
        assert urllib.request.urlopen(origin+"/"+APP).read()==st.zip
        form=urllib.parse.urlencode({"csrf":st.csrf,"server":"https://example.com","user":"fake","pass":"fake"}).encode()
        assert b"Conta pronta" in urllib.request.urlopen(origin+"/setup",data=form).read()
        saved_page=urllib.request.urlopen(origin+"/setup").read().decode()
        assert 'name="user" value="fake"' in saved_page
        assert 'name="pass" type="password" autocomplete="off"' in saved_page
        assert json.loads(urllib.request.urlopen(origin+"/pair/"+st.token).read())["user"]=="fake"
        try:
            urllib.request.urlopen(origin+"/pair/"+st.token)
            raise AssertionError("pairing should be single-use")
        except urllib.error.HTTPError as e: assert e.code==409
        packet=urllib.request.urlopen(origin+"/pair/"+st.token+"?callback=thiPhone1").read().decode("ascii")
        assert json.loads(packet[len("thiPhone1("):-2])["ok"] is True
    finally:
        server.shutdown(); server.server_close(); worker.join()
    print("OK: ZIP, manifesto, validação e pareamento HTTP local (dados fictícios).")

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--build",type=Path); p.add_argument("--self-test",action="store_true")
    p.add_argument("--fresh",action="store_true",help="Opcao legada: mantem o ID original por compatibilidade"); p.add_argument("--ip"); p.add_argument("--tv-ip"); p.add_argument("--port",type=int,default=80)
    a=p.parse_args()
    if a.self_test: self_test(); return
    if a.build:
        a.build.mkdir(parents=True,exist_ok=True)
        (a.build/APP).write_bytes(build())
        print("ZIP criado:",a.build/APP); return
    try:
        ip=str(ipaddress.IPv4Address(a.ip or local_ip()))
        if a.tv_ip: ipaddress.IPv4Address(a.tv_ip)
        if ipaddress.IPv4Address(ip).is_loopback or ipaddress.IPv4Address(ip).is_unspecified: raise ValueError()
    except (OSError,ValueError):
        print("Não consegui detectar o IP Wi-Fi. Veja nas configurações do celular e execute novamente com --ip SEU_IP."); raise SystemExit(2)
    if a.port!=80:
        print("ATENÇÃO: a TV pode aceitar apenas porta 80. Porta alternativa serve para diagnóstico.")
    try: server=ThreadingHTTPServer(("0.0.0.0",a.port),Handler)
    except OSError as e:
        print("FALHA ao abrir porta",a.port,":",e)
        print("Não altere o firmware nem faça root. Envie este erro para definirmos a alternativa."); raise SystemExit(3)
    server.state=State(ip,a.port,a.tv_ip,a.fresh)
    server.state.defaults={"server":os.environ.get("THI_SERVER",""),"user":os.environ.get("THI_USER","")}
    suffix=":"+str(a.port) if a.port!=80 else ""
    print("\nINSTALADOR thIAguinho IPTV — mantenha esta tela aberta.")
    print("Abra no navegador do celular: http://127.0.0.1"+suffix+"/setup")
    print("Versao do pacote:",VERSION)
    print("IP para digitar na TV:",ip)
    print("Celular e TV devem estar na mesma rede privada. Ctrl+C para desligar.")
    def open_browser():
        import subprocess
        try:
            result=subprocess.run(["termux-open-url","http://127.0.0.1"+suffix+"/setup"],check=False,timeout=15)
            if result.returncode: print("Abra no navegador: http://127.0.0.1"+suffix+"/setup",flush=True)
        except (OSError,subprocess.TimeoutExpired):
            print("Abra no navegador: http://127.0.0.1"+suffix+"/setup",flush=True)
    threading.Thread(target=open_browser,daemon=True).start()
    try: server.serve_forever()
    except KeyboardInterrupt: print("\nServidor encerrado. Conta temporária descartada.")
    finally: server.server_close()

if __name__=="__main__": main()
