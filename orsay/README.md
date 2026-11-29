# thIAguinho IPTV — Samsung Orsay 0.101 (candidata)
Aplicativo original, instalado como widget Orsay; versão web anterior preservada na branch main. Sem anúncios, ativação ou servidores de contas externos. Apenas listas e conteúdo autorizados. A televisão física UN43J5200 ainda precisa ser testada.
## Instalação a partir do Android
1. Instale Termux de fonte oficial (https://f-droid.org/en/packages/com.termux/). Celular e TV na mesma rede Wi-Fi privada, sem VPN.
2. Abra Termux e cole:
```sh
pkg install -y python curl && curl -fL https://raw.githubusercontent.com/tsvalencio-IA/IPTV-/orsay-native/orsay/install.sh -o "$HOME/instalar-iptv.sh" && bash "$HOME/instalar-iptv.sh"
```
3. O instalador verifica o ZIP e tenta a porta 80. Se funcionar, mostra o IP e abre o navegador local. Cadastre a conta no formulário (Xtream ou M3U). Não compartilhe o endereço da lista nem as credenciais publicamente.
4. Na TV, entre como develop, Smart Hub > Samsung Apps > Configuração IP > IP exibido pelo celular > Sincronizar aplicativos. Algumas versões do Smart Hub removem widgets de desenvolvimento anteriores na sincronização: confirme antes se deseja preservá-los. Abra thIAguinho IPTV e aguarde a tentativa de receber a conta; se necessário, selecione Receber conta do celular.
5. Teste catálogo e reprodução. Se precisar repetir o pareamento, salve novamente a conta no navegador local.
Se o endereço detectado não corresponder ao Wi-Fi, interrompa com Ctrl+C e execute `bash "$HOME/instalar-iptv.sh" --ip 192.168.x.x` com o IP real. Se a porta 80 não puder ser aberta, não faça root: reporte a mensagem. Um servidor HTTP externo por IP ou outro host da rede será necessário se a TV exigir porta 80 e Android a bloquear.
## Limites
O app usa AVPlay legado e plugin Player; não usa Tizen AVPlay, CDN ou HLS.js. O firmware pode rejeitar o ZIP, funções de reprodução, CORS, TLS, codec ou armazenamento local. M3U suporta listas de URLs HTTP(S); Xtream usa endpoints de categorias, canais, filmes, séries e episódios. O celular pode auxiliar metadados enquanto estiver rodando; não retransmite vídeo. Não se presume suporte a DRM, EPG, legendas ou transcodificação. Se o servidor IPTV exige TLS que a TV não suporta, a reprodução direta ainda pode falhar.
A página de configuração só atende loopback. Pareamento com token temporário e primeiro IP de TV que solicita o ZIP; transferência local HTTP não criptografada, portanto utilize somente rede doméstica confiável. O token está no ZIP local, não no GitHub. Conta na memória do celular e armazenamento local da TV (se suportado); não há criptografia em repouso garantida. Nenhuma credencial no GitHub, servidor público, log ou artefato. Se trocar a conta, remova os favoritos antigos (links podem conter credenciais). Encerrar o Termux descarta a conta temporária.
## Build e testes
`python3 orsay/installer.py --self-test` valida ZIP/XML, pareamento e HTTP local com dados fictícios. `python3 orsay/installer.py --build dist` gera pacote sem configuração. O pacote local usa manifesto dinâmico com tamanho real e IP do celular. GitHub Actions verifica sintaxe ES5 aproximada e gera ZIP para inspeção; não simula o hardware. 
Referências: Samsung Legacy Platform FAQ; SamsungTV_IPTV e Jellyfin Orsay (formato de sincronização). Implementação original, sem incorporar código de apps comerciais.
