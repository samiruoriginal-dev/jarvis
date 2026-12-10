# Jarvis — assistente pessoal

**Abrir:** dois cliques em `Abrir Jarvis.bat`. (Se o Ollama estiver desligado, o Jarvis liga sozinho.)

**Primeiro teste:** `Jarvis, acha minhas anotações de biologia e faz um resumo pra prova.`
Depois: `Agora transforma isso em dez perguntas e coloca o gabarito no final.` →
`Salva os dois numa pasta chamada Revisão e abre o arquivo de perguntas.`

**Configurações (⚙ no canto):**
- *Pastas*: quais o Jarvis pode acessar. Duplo clique alterna “Envio remoto” (autoriza mandar conteúdo dela ao FreeLLMAPI).
  Começa só com `Documentos`, sem envio remoto.
- *FreeLLMAPI*: endereço (padrão `http://localhost:3001/v1`), modelo (`auto`, `auto:smart`…) e a chave `freellmapi-…`
  (pegue em http://localhost:3001 → Keys). A chave fica no Gerenciador de Credenciais do Windows (“Jarvis/FreeLLMAPI”), nunca em arquivo ou log.
  Botão **Testar FreeLLMAPI** lista os modelos.
- *Modelo local*: `qwen3:14b` (Ollama). Sem chave, tudo roda local (mais lento).
- *Consultas na internet*: ligadas por padrão, todas sem chave. **Tempo** vem do Open-Meteo (temperatura de verdade,
  agora, hoje e amanhã; salve sua cidade em Configurações), **cotação** vem da AwesomeAPI (dólar, euro, bitcoin…) e o
  resto (notícias, fatos recentes) do DuckDuckGo, sempre citando a fonte. A consulta sai do PC para esses serviços e os
  resultados vão ao provedor que responde (local ou remoto, conforme a escolha). Dá para desligar em
  Configurações → “Permitir consultas na internet”; desligadas, ele diz que não consegue confirmar dados atuais.
  Duas travas no mesmo pedido: **depois de ler a internet**, qualquer ação no PC (escrever, salvar, abrir, mandar,
  memorizar…) pergunta antes; e **depois de ler arquivo, tela ou página**, ele mostra o texto que vai sair para a internet
  e só busca com o seu “sim”.

**Uso:** clique em **Microfone** e fale (a onda mostra o que o microfone capta). Ele envia **2 segundos depois da sua última palavra**
(aparece “Enviando em 4… 3… 2… 1…”; se você voltar a falar, a contagem some e tudo vira uma mensagem só). Ventilador, chiado e
teclas não contam como fala; só ruído não envia nada. **Enviar agora** manda na hora; **Cancelar** joga a gravação fora.

**Atender por “Jarvis”** (Configurações): o microfone fica aberto e ele só reage quando a frase começa com “Jarvis” —
ex.: “Jarvis, diminui o volume”. Depois de cada resposta, por ~8 s, pode falar sem o nome (“mais um pouco”).
“Jarvis, pode descansar” volta a esperar o nome. “Jarvis, para” interrompe uma resposta longa. O que ele ouve enquanto
ele mesmo fala é tratado como eco e ignorado. **Atalho global** (padrão `Ctrl+Alt+J`, muda em Configurações): começa a
ouvir; se ele estiver falando ou trabalhando, interrompe. Ícone na bandeja: aceso = escutando; um clique liga/desliga.
Com o JARVIS minimizado aparece um painel pequeno no canto (onda, contagem, ação atual) que não rouba o foco.

**No PC:** “Abre o Bloco de Notas e escreve uma lista com…”, “Salva isso em Documentos como …” (confere o arquivo no disco),
“Abre o Roblox Studio. Agora volta pra janela anterior”, “Coloca o volume em 30%. Agora abaixa mais um pouco”,
“Pausa a música / continua / próxima faixa”, “Procura em Downloads o PDF mais recente e abre”.
**Na web:** “Jarvis, como está o tempo hoje?”, “Qual a cotação do dólar?”, “Quais as notícias de hoje?” —
ele pesquisa, lê os resultados e cita a fonte; se a busca falhar, diz que não deu para confirmar.
**Leitura de tela:** “O que está aparecendo na minha tela?” — ele prioriza o elemento focado e o conteúdo
visível, avisa quando um texto foi cortado e quando a leitura veio de OCR (que pode ter erros). Campo de
senha nunca tem o conteúdo lido: aparece só como “[campo de senha, conteúdo oculto]”.
Pastas pessoais (Downloads, Área de Trabalho…) são liberadas em Configurações → *Pastas pessoais*; liberar acesso local
**não** libera envio ao FreeLLMAPI. Para sobrescrever ou excluir, ele diz o nome e espera “sim” (por voz ou botão).

Ele responde em voz e na tela. Voz: neural local (Piper), escolha e ouça em Configurações → Voz do JARVIS.
O núcleo mostra o estado: Pronto, Ouvindo (onda), Transcrevendo, Pensando (anéis girando), Falando (núcleo aceso). **■ Parar** interrompe tarefa ou fala.
Se você falar/digitar enquanto ele trabalha, a frase fica guardada com as opções *Enviar quando terminar* ou *Parar e enviar agora*.
Microfone mudo? Configurações → Microfone → escolha outro e use **Testar microfone** (mesmo medidor, sem chamar a IA).
Ele pede confirmação antes de excluir, sobrescrever ou enviar conteúdo de pasta não autorizada.
Se o FreeLLMAPI cair, aparecem **Tentar de novo** e **Fazer no modelo local**; nada do que foi feito se perde.

Rascunhos: `%LOCALAPPDATA%\Jarvis\rascunhos` · Config e log: `%APPDATA%\Jarvis`.

---

## No Linux

O JARVIS também roda no Linux (testado no Ubuntu 24.04, sessão X11). O código do Windows continua igual: a parte do Linux
fica em `pc_linux.py`, `tela_linux.py` e `plataforma.py`, e o resto escolhe o caminho certo sozinho.

**Instalar (uma vez):** na pasta do projeto, `./instalar-linux.sh`. Ele instala os pacotes do sistema (apt), cria o ambiente
Python em `.venv` e põe o **JARVIS** no menu de aplicativos. Para a IA local: `curl -fsSL https://ollama.com/install.sh | sh`
e `ollama pull qwen3:14b` (ou use Gemini/Codex nas Configurações).
**Abrir:** pelo menu de aplicativos ou `./abrir-jarvis.sh`.
**Conferir:** `cd jarvis && ../.venv/bin/python teste_linux.py` abre um editor, escreve, salva, mexe no volume e testa voz e OCR
(usa uma pasta temporária e devolve o volume como estava).

**O que muda no Linux:**
- *Sessão X11*: o controle de janelas (focar, digitar conferindo, Salvar como, “volta pra janela anterior”, atalho global)
  usa o X11. No **Wayland**, escolha a sessão “Xorg/X11” na tela de login; senão, só os apps do XWayland obedecem.
- *Bloco de notas* vira o editor de texto instalado (gedit, Editor de Texto do GNOME, Mousepad, Kate…); *calculadora*,
  *terminal*, *gerenciador de arquivos* e os outros apps vêm dos atalhos `.desktop` do sistema.
- *Volume* pelo PulseAudio/PipeWire (`pactl`) ou ALSA (`amixer`); *música* (pausar, continuar, próxima) por qualquer player
  com MPRIS (Spotify, VLC, Rhythmbox, navegadores), pelo `playerctl`.
- *“O que está na tela”* lê pela acessibilidade do Linux (AT-SPI) e, quando falta texto, pelo OCR do **Tesseract**
  (local, sem internet). No Chrome/Chromium, abra com `--force-renderer-accessibility` para ele ler a página; o Firefox já expõe.
- *Voz*: a neural (Piper) é a mesma; a de reserva é o **eSpeak NG**. O Whisper (ouvir) é o mesmo.
- *Chaves* (FreeLLMAPI, Gemini, Codex) ficam no **chaveiro do sistema** (GNOME Keyring/KWallet, pelo `secret-tool`).
  Sem chaveiro, vão para `~/.config/jarvis/chaves.json`, legível só pelo seu usuário.
- *WhatsApp*: não existe WhatsApp Desktop para Linux, então ele não procura contato pelo nome. Diga o número
  (“manda no WhatsApp para 11 91234-5678 dizendo oi”) e ele abre o rascunho no **WhatsApp Web** para você enviar.
- *E-mail*: sem Outlook; ele abre o rascunho no seu programa de e-mail (Thunderbird, Evolution…) para você enviar.
- *Power Automate* só existe no Windows.

Rascunhos: `~/.local/share/jarvis/rascunhos` · Config, log e memória: `~/.config/jarvis`.
