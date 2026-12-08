# IPTV Fácil — LG webOS 0.1.0
Primeira candidata funcional para webOS 24/25/26. Mantém a Samsung Orsay em sua branch original. Não fornece conteúdo IPTV nem inclui credenciais. Cadastro Xtream direto na TV, reprodução HTML5 nativa, HLS preferencial; MPEG-TS alternativo sem garantia, depende da TV e fornecedor. Não há proxy nem Termux. API exige acesso HTTP/HTTPS compatível e resposta autorizada pelo provedor; CORS/TLS/codecs precisam ser validados na LG. Favoritos, histórico e conta no armazenamento local; sem sincronização remota ou cobrança nesta candidata. Modo Fácil padrão, modo completo com maior densidade. Controle por setas, OK, Voltar 461, ponteiro e botões visíveis. Menus internos, sem confirm() do navegador. Sem multicanais simultâneos.

## Compilação
`npm install -g @webos-tools/cli`; `ares-package webos/app -o dist`. O workflow LG gera IPK e executa regressão em Chromium com dados fictícios. Teste físico via Developer Mode da LG: https://webostv.developer.lge.com/develop/getting-started/developer-mode-app . A instalação em loja requer aprovação LG; IPK não é APK e não se instala simplesmente clicando no arquivo na TV. Nenhum custo contratado. Ainda não validado em hardware.

## Comercial
Licenças, pagamento, publicação e portal de suporte são fases posteriores. Não há cobrança nesta versão. Uso somente de conteúdo autorizado.