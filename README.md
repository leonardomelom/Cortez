# Fábrica de Cortes GTA 6

Roda sozinha no seu Mac: acha as lives novas de GTA 6 dos streamers que você liberou, usa a
skill **stream-clips** para cortar os melhores momentos em Reels verticais (facecam em cima,
jogo embaixo, título e legenda palavra por palavra em PT-BR) e publica no Instagram pela
**API oficial da Meta**, de graça, com crédito ao streamer em todo post.

```
a cada 10 min (launchd)
  └─ publicar   o Reel cuja hora chegou (upload direto do Mac para o Instagram)
  └─ cortar     a cada 2 h: lives novas dos streamers liberados -> skill stream-clips
                (Whisper local + claude -p escolhe os momentos + render 9:16)
  └─ planejar   reserva um horário para cada clipe com nota >= 60 (o melhor sai primeiro)
  └─ limpar     apaga os arquivos locais antigos
```

Custo: zero além do que você já tem. Nada de Metricool, bucket ou API paga. A única coisa
que gasta assinatura é o `claude -p` que escolhe os momentos de cada live.

## O que você precisa

- Mac com Apple Silicon (M1 ou mais novo) e Homebrew.
- Claude Code instalado e logado.
- Uma conta de Instagram **Profissional** (Criador ou Empresa) só para os cortes.
- Uma conta gratuita na Meta for Developers (para gerar o token da API).

## Instalação

```bash
cd fabrica-cortes-gta6
./setup.sh
```

O `setup.sh` instala ffmpeg e deno (via brew), instala a skill a partir do zip em
`~/Downloads` (se ainda não estiver em `~/.claude/skills/stream-clips`), roda o setup dela,
cria o ambiente Python do app e copia `config.toml` e `.env` a partir dos modelos.

### 1. Instagram (token da API oficial, grátis)

1. No app do Instagram, deixe a página de cortes como conta **Profissional**
   (Configurações → Tipo de conta e ferramentas → Mudar para conta profissional → Criador).
2. Entre em developers.facebook.com com a sua conta do Facebook e crie um app
   (Meus apps → Criar app). No caso de uso, escolha a opção de **gerenciar mensagens e
   conteúdo no Instagram** (é a "Instagram API with Instagram Login").
3. No painel do app, vá em **Instagram → configuração da API com login do Instagram**.
   Em "Gerar tokens de acesso", clique em **Adicionar conta** e entre com a página de cortes.
   Aceite as permissões (incluindo publicar conteúdo).
4. Clique em **Gerar token**, copie e cole em `INSTAGRAM_TOKEN` no `.env`.
5. No `config.toml`, em `[instagram] conta_esperada`, coloque o @ da página de cortes.
6. Confira:
   ```bash
   .venv/bin/python -m fabrica conta
   ```

O app pode ficar em modo de desenvolvimento: não precisa de revisão da Meta para publicar na
sua própria conta. O token dura 60 dias e o app renova sozinho toda semana. Se um dia ele
expirar (Mac desligado por semanas), gere outro no mesmo lugar e cole no `.env`.

### 2. Streamers

Para cada streamer, adicione um bloco `[[streamers]]` no `config.toml`. **Ele só entra se
`permissao = true`.** Antes de liberar, confira as regras de corte dele (painel da Twitch, bio,
Discord) e anote onde viu em `regras`.

Se o recorte da facecam sair errado, preencha `cam = "x,y,w,h"`, a posição da câmera em
frações da tela (ex.: câmera no canto inferior direito ≈ `0.775,0.45,0.194,0.286`). Abra
`dados/clipes/<id>.jpg` para conferir.

### 3. Testar e ligar

```bash
.venv/bin/python -m fabrica testar             # confere skill, Claude, streamers e Instagram
.venv/bin/python -m fabrica rodar --simular    # corta de verdade, mas só MOSTRA o que publicaria
.venv/bin/python -m fabrica rodar              # busca e corta agora; os Reels entram na fila
.venv/bin/python -m fabrica instalar-agendador # passa a rodar sozinho a cada 10 min
```

A API do Instagram não agenda posts: quem publica na hora certa é o próprio app. Então o Mac
precisa estar ligado e acordado nos horários. Em Ajustes do Sistema → Bateria/Energia, ative
"Impedir repouso automático quando a tela estiver desligada" (com o carregador ligado). Se o
Mac estava dormindo na hora de um Reel, ele ganha um horário novo em vez de sair atrasado.

## Dia a dia

```bash
.venv/bin/python -m fabrica status    # fila, links dos publicados, últimos erros
.venv/bin/python -m fabrica pausar    # botão de emergência (não corta nem publica mais nada)
.venv/bin/python -m fabrica retomar
```

Logs em `dados/logs/` (o log completo de cada execução da skill fica em `skill-*.log`).

## Travas de segurança

- **Permissão:** só corta streamers com `permissao = true`. Se você tirar a permissão, os
  clipes dele que ainda não saíram viram `bloqueado`.
- **Crédito automático:** todo post leva `🎥 Créditos: <streamer> | ao vivo em <link>`, e a
  legenda nunca é cortada antes do crédito.
- **Conta certa:** antes de publicar, o app confere de qual conta é o token. Se não for a
  `conta_esperada`, pausa tudo e avisa.
- **Nota mínima:** só vai ao ar o que a IA avaliou com `nota_minima_para_postar` ou mais.
- **Sem post duplicado:** se uma publicação cair no meio, a próxima rodada confere no
  Instagram se ela já saiu antes de tentar de novo.
- **Validade:** clipe que não conseguiu horário em 36 h vira `expirado` (corte velho não viraliza).

## Ajustes úteis (`config.toml`)

| chave | o que faz |
|---|---|
| `canal.palavras_chave` | títulos que contam como GTA 6 (inclua `vice city`: muita live não diz "GTA 6") |
| `cortes.cortes_por_hora` | volume de cortes por hora de live (mín./máx. por live) |
| `cortes.buscar_a_cada_minutos` | de quanto em quanto tempo procura lives novas (padrão 120) |
| `postagem.modo` | `janelas` (horários fixos) ou `asap` (o quanto antes, respeitando o intervalo) |
| `postagem.maximo_por_dia` | teto de Reels por dia |
| `skill.modelo` | `sonnet` para gastar menos da assinatura do Claude |
| `skill.cookies` | `chrome` para Kick e lives do YouTube que pedem login |

## Coisas que você deve saber

- **YouTube não monetiza corte puro** ("conteúdo reutilizado" sem comentário). Por isso o foco
  aqui é Instagram, para crescer seguidores.
- A skill transcreve em português com o Whisper `base`. O `tiny` (padrão da skill) deixa o
  português embolado e a IA escolhe pior. O app grava isso em `~/StreamClips/settings.json`.
- Bug da skill: se o download do modelo de rosto falhar no setup, todo clipe quebra no OpenCV 5.
  O app baixa o modelo de um espelho e confere antes de cada rodada.
- A skill sai com "sucesso" mesmo quando todos os clipes falham. O app trata 0 clipes como erro.
- A primeira transcrição de uma live longa demora (cerca de 1 a 3 min por hora de live num M1,
  mais com o `base`). Lives ao vivo são retomadas: a cada busca só o trecho novo é cortado
  (quando a live cresceu pelo menos 30 min).
- Live em que a IA não acha nada forte é marcada como analisada e não é tentada de novo. Erro
  de verdade (download, login etc.) tem até 3 tentativas; depois disso, só volta se a live crescer.
- O Instagram limita quantos posts uma conta publica pela API por dia; `python -m fabrica conta`
  mostra quanto já foi usado. Com o padrão de 6 Reels por dia, a folga é grande.

## Ferramentas de vídeo (montagem manual)

Além da fábrica automática, a pasta `ferramentas/` tem os montadores usados para os vídeos
que foram ao ar no @marretaplays6. Todos rodam com o Python do ambiente da skill
(`~/.streamclips/venv/bin/python`), que já tem Whisper, Pillow e numpy.

| Script | Formato | Exemplo |
|---|---|---|
| `cortar_stack.py` | **corte de live** (o que mais rendeu): facecam grande em cima, gameplay embaixo, título de gancho e legenda da fala do streamer | `exemplos/corte_javali.json` |
| `montar_dica.py` | **curiosidade narrada**: selo + título, gameplay no meio, narração com voz sintética e legenda | `exemplos/curiosidade_ovni.json` |
| `montar_dica2.py` | **curiosidade com reação**: alterna narração e trechos em que o streamer reage com o áudio original | `exemplos/reacao_et.json` |
| `transcrever_clipes.py` | transcreve uma pasta de clipes da Twitch para achar os melhores momentos | |

```bash
# 1. baixar clipes da semana de um canal (lista + download)
~/.streamclips/venv/bin/yt-dlp --flat-playlist -J "https://www.twitch.tv/alanzoka/clips?filter=clips&range=7d"
~/.streamclips/venv/bin/yt-dlp -f "best[height<=1080]" -o "clipes/%(id)s.%(ext)s" URL_DO_CLIPE

# 2. montar um corte a partir de um roteiro JSON
~/.streamclips/venv/bin/python ferramentas/cortar_stack.py ferramentas/exemplos/corte_javali.json saida.mp4
```

Os roteiros indicam os trechos de cada clipe (`[arquivo, início, fim]`), o título e, quando
precisa, a legenda corrigida (o Whisper erra gíria e nomes; o texto do roteiro é usado e o
Whisper só dá os tempos). `cam` é a posição da facecam do streamer em frações da tela.

Para os vídeos narrados, instale a voz pt-BR grátis e local (Piper, voz "Cadu") uma vez:

```bash
ferramentas/instalar_voz.sh
```

Variáveis opcionais: `FABRICA_ARROBA` (o @ que aparece no vídeo), `FABRICA_AVATAR` (imagem
redonda ao lado do @, padrão `ferramentas/avatar.png` se existir), `FABRICA_TTS` e
`FABRICA_TRABALHO` (pastas da voz e dos arquivos temporários).

Cuidados que valem para qualquer vídeo: só use streamers que liberam cortes, sempre com
crédito; marque como conteúdo com IA quando a narração for sintética; evite cutscenes e
spoilers da história (a Rockstar derruba); e prefira momentos claros e com reação forte
(nos testes, vídeo escuro foi o que menos teve views).

## Testes

```bash
python3 -m unittest discover -s tests -v
```

Os testes de publicação rodam contra uma API do Instagram falsa local, sem internet.
