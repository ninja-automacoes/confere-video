# confere-video

[English](README.md)

Skill grátis de agente que confere um vídeo pronto antes de você postar. Um comando, uma linha por item, código de saída 1 se algo falhar. Seu agente para de "olhar o vídeo" e passa a testá-lo.

Pega o que faz um Reel parecer quebrado no celular:

| item | como |
|---|---|
| trecho preto ou de uma cor só | ffmpeg `signalstats` |
| quadro parado (1,5 s ou mais) | ffmpeg `freezedetect` |
| silêncio no meio, áudio mudo, vídeo sem áudio | ffmpeg `silencedetect` |
| volume (LUFS) e pico | ffmpeg `loudnorm` |
| texto fora da zona segura da plataforma, texto cortado na borda | OCR (opcional) |
| rosto que some, texto em cima do rosto | detecção de rosto (opcional, macOS) |

Só o que falhou ganha quadro (1 a 3 JPGs): o agente só abre imagem quando há o que ver.

## Saída real

Rodado num Reel nosso já publicado (`reel.mp4`, 1080x1920, 15 s). As mensagens saem em inglês:

```text
$ python scripts/confere_video.py reel.mp4 --faces --out frames
OK      format: 1080x1920, 15.4s
OK      black-frame: no black or single-color stretch
FAILED  frozen-frame: picture frozen at 9.9s to the end
OK      silence: no silence of 1.5s or more
OK      loudness: -16.3 LUFS, peak -1.4 dBTP
OK      text-safe-zone: all text read is inside the zone (zone x 110-970, y 150-1500 of 1080x1920)
OK      text-cut: no text on the edge
OK      face-present: face present
OK      text-on-face: no text over a face
RESULT: 1 failed. Look only at these frames: frames/reel_9.9s.jpg
$ echo $?
1
```

A falha é um achado real: o cartão final fica 5 s parado. Aqui é de propósito, por isso a skill manda o agente avisar em vez de "consertar". O quadro salvo está em `assets/example-failed-frame.jpg`.

## Instalar

Como skill de agente, copie a pasta para o diretório de skills (Claude Code: `~/.claude/skills/confere-video`). O agente lê o `SKILL.md` e sabe quando e como rodar.

Sozinho:

```bash
python scripts/confere_video.py video.mp4 --profile reels-9x16
```

Precisa de Python 3.9+ e `ffmpeg`/`ffprobe` no PATH. Nenhum pacote pip. Roda em macOS, Linux e Windows.

## Perfis

| perfil | quadro | zona do texto | para |
|---|---|---|---|
| `reels-9x16` (padrão) | 1080x1920 | x 110-970, y 150-1500 | Instagram Reels, TikTok |
| `shorts` | 1080x1920 | x 110-970, y 150-1500 | YouTube Shorts |
| `youtube-16x9` | 1920x1080 | x 65-1855, y 60-1020 | YouTube longo |

A zona escala com a resolução real. Vídeo com proporção errada para o perfil reprova no item `format`.

## Opções e códigos de saída

`--faces`, `--no-ocr`, `--all-text`, `--no-audio-ok`, `--lufs MIN MAX`, `--peak-max`, `--out DIR`, `--strict`, `--json`. Veja `--help`.

`0` nada falhou. `1` algo falhou. `2` sem ffmpeg ou arquivo ilegível. O que não pôde rodar sai como `SKIPPED` e nunca conta como aprovado; `--strict` faz esses itens saírem com 1.

## OCR e rosto são opcionais

- macOS: Apple Vision, compilado uma vez com `swiftc` (ferramentas de linha de comando do Xcode). Dá texto e rosto.
- Linux/Windows: texto com `tesseract`, se estiver no PATH. Sem rosto.
- Nenhum dos dois: esses itens saem `SKIPPED` com aviso claro. As checagens de áudio e imagem rodam do mesmo jeito.

Por padrão só se confere texto com cara de legenda (metade de baixo, 1 a 3 caixas), pra gravação de tela e print não dar alarme falso. `--all-text` confere tudo.

## Testes

```bash
pip install pytest
pytest tests
```

Os testes geram os próprios vídeos com ffmpeg (preto, parado, silêncio, estourado, baixo demais).

## Feito por

[@ninja.automacoes](https://instagram.com/ninja.automacoes). Montamos fluxos de agente que editam vídeo. Se você quer a linha de edição inteira, não só o conferidor, veja a [Fábrica de Conteúdo](https://fabrica.ninjadasautomacoes.com.br/?utm_source=github&utm_campaign=confere-video).

Licença MIT.
