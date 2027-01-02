# Versões do AquaLink

Clique no número para ver o código daquela versão.

| Versão | Destaque | Código |
| --- | --- | --- |
| [8.0.0](https://github.com/Witoree/AquaLink/tree/v8.0.0) | Interface refeita, com o visual Aero de volta. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v8.0.0.zip) |
| [7.2.0](https://github.com/Witoree/AquaLink/tree/v7.2.0) | Vídeos de posts públicos do Reddit sem login. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v7.2.0.zip) |
| [7.1.0](https://github.com/Witoree/AquaLink/tree/v7.1.0) | Versão para Linux. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v7.1.0.zip) |
| [7.0.0](https://github.com/Witoree/AquaLink/tree/v7.0.0) | Busca de mídia pública em players incorporados pelo Chrome ou Edge. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v7.0.0.zip) |
| [6.1.0](https://github.com/Witoree/AquaLink/tree/v6.1.0) | Compressão em lote por limite de tamanho. Código reconstituído. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v6.1.0.zip) |
| [6.0.0](https://github.com/Witoree/AquaLink/tree/v6.0.0) | Criação de GIFs com sequência de fotos e ajustes por quadro. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v6.0.0.zip) |
| [5.0.0](https://github.com/Witoree/AquaLink/tree/v5.0.0) | Pacote portátil e lançador com cache. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v5.0.0.zip) |
| [4.1.0](https://github.com/Witoree/AquaLink/tree/v4.1.0) | Atualização do motor e sessão opcional do navegador. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v4.1.0.zip) |
| [4.0.1](https://github.com/Witoree/AquaLink/tree/v4.0.1) | Temas claro e escuro. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v4.0.1.zip) |
| [4.0.0](https://github.com/Witoree/AquaLink/tree/v4.0.0) | Conversor de mídia local. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v4.0.0.zip) |
| [3.1.1](https://github.com/Witoree/AquaLink/tree/v3.1.1) | M4A por padrão para áudio, com opções MP3 e WAV. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v3.1.1.zip) |
| [3.1.0](https://github.com/Witoree/AquaLink/tree/v3.1.0) | Modo somente áudio. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v3.1.0.zip) |
| [3.0.0](https://github.com/Witoree/AquaLink/tree/v3.0.0) | Download de vídeo em MP4 com seleção de qualidade. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/v3.0.0.zip) |
| [Anterior à 3.0](https://github.com/Witoree/AquaLink/tree/pre-3) | AQUA//LINK sem número de versão declarado. | [ZIP](https://github.com/Witoree/AquaLink/archive/refs/heads/pre-3.zip) |

## Origem das cópias

- **7.0.0** vem da pasta do projeto. A receita de compilação atual é `AquaLink-portable.spec`.
- **6.1.0** foi reconstituída a partir do backup anterior à 7.0.0, do pacote 6.0.0 e dos três módulos de conversão e compressão de 22/11/2026. A [descrição da 6.1.0](https://github.com/Witoree/AquaLink/tree/v6.1.0) detalha a origem dos arquivos. A equivalência com o executável original não foi testada.
- **4.0.0 a 6.0.0** foram recuperadas dos respectivos pacotes de fontes. Na 4.1.0, o arquivo de compilação foi adaptado para usar caminhos relativos e os hooks Tcl/Tk do PyInstaller.
- **Série 3 e anterior** vêm dos backups disponíveis. Alguns não incluíam os scripts de compilação. As receitas que dependiam de caminhos privados da máquina ficaram fora da publicação.

Os avisos de dependências em [licenses](licenses) acompanham o projeto. O aviso MIT do lançador se refere a `AquaLinkLauncher.cs`. O documento de componentes herdado da 6.0.0 registra as versões das ferramentas daquela época. Confira os avisos correspondentes antes de redistribuir binários.
