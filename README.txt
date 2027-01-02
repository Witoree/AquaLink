AQUALINK 7.2.0
Baixar e converter, no seu computador.

NOVIDADES
- Reddit: vídeos de posts públicos são baixados sem conta e sem sessão do
  navegador. Posts removidos, privados ou restritos continuam exigindo sessão.
- Versão para Linux de 64 bits, com instalador por usuário.
- Busca no Chrome ou no Edge por mídia pública carregada em players incorporados
  quando o motor não reconhece o endereço da página.
- Nova aba Comprimir vídeos, com fila em lote e limite de tamanho por vídeo.
- Conversor com MP4, MKV, MOV, WebM, AVI e GIF.
- Áudio em M4A, MP3, WAV, FLAC, AAC, OGG, Opus, AIFF e WMA.
- Nova aba Criar GIFs: fotos em sequência, com ordem visível e ajustável.
- Ajustes de tempo por imagem, tamanho, enquadramento e repetição do GIF.
- Lançador renovado na primeira preparação e verificações independentes
  de ferramentas em paralelo; cache das próximas aberturas preservado.
- A janela aparece pronta, sem o retângulo branco durante a construção.
- Ferramentas são verificadas em segundo plano; versões já conferidas são lembradas.
- Interface aqua simplificada, com temas claro e escuro.
- Barra de título combina com o tema em versões compatíveis do Windows.
- Três modos: vídeo + áudio, somente vídeo sem áudio, ou somente áudio.
- Motor oficial yt-dlp 2026.10.23.233055, verificado por SHA-256.

COMO ABRIR
LINUX: extraia o pacote e execute ./install.sh para criar o atalho no menu.
Também é possível abrir ./AquaLink direto da pasta extraída.
Preferências e motor atualizado ficam em ~/.local/share/AquaLink.
Para desinstalar: ~/.local/opt/AquaLink/install.sh --remove

EXE: abra AquaLink-7.2.0.exe. Na primeira vez, ele prepara os arquivos em
%LOCALAPPDATA%\AquaLink\app. Uma pequena janela mostra o andamento.
Nas próximas aberturas, os arquivos prontos são reutilizados.
Não exige instalar Python e não exige acesso de administrador.

ZIP PORTÁTIL: extraia o ZIP inteiro e abra AquaLink.exe dentro da pasta
AquaLink-7.2.0. Mantenha a pasta _internal junto ao executável.
A versão ZIP já está descompactada após extração e abre diretamente.

BAIXAR
Cole um link por linha, escolha o modo e qualidade, indique a pasta e baixe.
Para páginas com player incorporado, a busca complementar usa um perfil
temporário do Chrome ou Edge com a opção Sem sessão selecionada.
No ZStream, dê play na janela do navegador que o AquaLink abrir. Se o site
pedir verificação, conclua-a nessa janela. A busca aguarda até 90 segundos.
Vídeo + áudio: MP4. Somente vídeo: MP4 sem faixa de áudio, mesmo quando
a fonte original vem com áudio. Somente áudio: M4A, MP3 ou WAV.
Metadados e capa continuam disponíveis; capa fica desativada no modo
somente vídeo, para manter apenas a faixa de vídeo desejada.
Arquivos existentes não são substituídos pelo novo modo somente vídeo.

SESSÃO DO NAVEGADOR (OPCIONAL)
Se o site pedir verificação, selecione explicitamente sua sessão Brave,
Chrome, Edge ou Firefox, ou um arquivo cookies.txt Netscape exportado por
você. Feche o navegador antes de usar sua sessão. A escolha vale até fechar
o AquaLink. O aplicativo não pede senha. Bloqueios do próprio site ou do
Windows ainda podem impedir o download; o painel informa a causa.

CONVERTER ARQUIVOS
Abra Converter arquivos e adicione um ou vários arquivos locais.
Vídeo: MP4, MKV, MOV, WebM, AVI e GIF.
Áudio: M4A, MP3, WAV, FLAC, AAC, OGG, Opus, AIFF e WMA.
Escolha formato, qualidade e pasta, e clique em Converter arquivos.
Copiar vídeo sem recodificar acelera trocas de contêiner com codecs compatíveis.
Originais são preservados. Resultados recebem " - convertido" no nome.
O botão Parar cancela a operação e limpa temporários incompletos.
GIF não possui áudio; os perfis de qualidade controlam resolução e quadros.

CRIAR GIFS
Abra Criar GIFs e adicione fotos usando o seletor de sequência.
Cada clique acrescenta uma imagem à ordem escolhida. Os números mostram
qual foto vem primeiro, segundo e assim por diante. Seleções por Shift
acrescentam o intervalo na ordem exibida. Confira a lista antes de criar.
Você também pode reorganizar a sequência depois de adicionar as imagens.
Na lateral direita, ajuste o tempo por imagem, tamanho, enquadramento e
repetição. Tempos menores deixam a animação mais rápida.
Escolha a pasta e crie o GIF. As fotos originais são preservadas.

COMPRIMIR VÍDEOS
Abra a aba Comprimir vídeos no topo. Adicione arquivos ou uma pasta de vídeos.
Ajuste o limite por arquivo no controle deslizante ou digite o valor em MB.
Escolha a pasta de saída e clique em Comprimir em lote. Cada resultado fica
em MP4. Metas pequenas podem reduzir a qualidade, os quadros e o áudio.
O app mantém os arquivos originais, exibe o tamanho de cada resultado e
avisa se um vídeo inteiro não couber no limite escolhido.

TEMA E ATALHOS
Claro/Escuro no cabeçalho. A preferência é lembrada na próxima abertura.
Ctrl+1: Baixar mídia. Ctrl+2: Converter arquivos. Ctrl+3: Criar GIFs.
Ctrl+4: Comprimir vídeos.
Delete na fila do conversor: remover a seleção.

FERRAMENTAS
Inclui yt-dlp, FFmpeg, FFprobe, Node.js, Python, Tcl/Tk e Pillow.
Atualizar motor consulta o canal nightly oficial do yt-dlp e verifica SHA-256
antes de instalar a atualização local. Não troca um motor válido por um mais antigo.
Licenças e fontes dos componentes: THIRD_PARTY.txt e pasta licenses.
