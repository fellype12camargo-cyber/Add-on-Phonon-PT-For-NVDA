# Phonon PT: add-on de vozes neurais para o NVDA

Vozes neurais Phonon (Gradium) em português do Brasil, rodando offline. Desde a versão 0.2.0, **o modelo e as vozes já vêm dentro do add-on**: quem recebe não precisa de token nem de internet.

## Como funciona

- **Processo separado (64 bits):** `phonon_host.exe` carrega o modelo uma vez só e fica aberto. O áudio chega em streaming, e a fala começa no primeiro bloco gerado.
- **Interrupção imediata:** ao apertar Ctrl ou navegar, o NVDA para o áudio na hora.
- **Índices:** o "ler tudo" acompanha o cursor normalmente.
- **Configurações** (NVDA+Ctrl+V): voz, velocidade, aumento especial de velocidade, tom e volume.
- **Tom:** o Phonon não tem controle de tom próprio, então o add-on muda a altura no áudio, sem mudar a velocidade. 50 é a voz natural; 0 e 100 ficam meia oitava abaixo e acima. A opção do NVDA "mudança de tom para maiúsculas" também funciona ao soletrar. A faixa fica em `PITCH_SEMITONES`, no driver.
- **Menu Ferramentas > Phonon PT:** importar voz, remover voz importada, abrir a pasta das vozes e diagnóstico. O modelo já vem no add-on, então não há opção de baixar; o download só acontece no `build.bat`, ao compilar.

## Pronúncia (normalização em português)

Antes de mandar o texto ao Phonon, o add-on corrige casos que o normalizador do modelo errava. O código fica em `synthDrivers\phononPT\ptbr.py`.

- **Letras:** ao soletrar ou digitar, cada letra é falada pelo nome ("érre", "ésse", "agá", "cê cedilha"...), e não mais "cerre" ou "cesse".
- **Hora:** "23:15" vira "vinte e três horas e quinze minutos". Os segundos só são falados quando existem.
- **Data:** "27/11/2026" vira "vinte e sete de novembro de dois mil e vinte e seis". O dia 1 é falado "primeiro".
- **Números:** todos são escritos por extenso antes de chegar ao Phonon, porque o normalizador dele lia "105" como "cem cinco" e "200" como "dois cem".
  - Inteiros e milhares: "105" vira "cento e cinco"; "1.500" vira "mil e quinhentos"; também vai até milhões, bilhões e trilhões.
  - Decimais: "3,14" vira "três vírgula catorze"; "2,05" vira "dois vírgula zero cinco".
  - Dinheiro: "R$ 10,50" vira "dez reais e cinquenta centavos". Também funciona com US$ e €.
  - Porcentagem: "50%" vira "cinquenta por cento".
  - Ordinais: "1º" vira "primeiro"; "2ª" vira "segunda"; "21º" vira "vigésimo primeiro".
  - Horas abreviadas: "2h30" vira "duas horas e trinta minutos".
  - Versões e IPs: "1.0.1" vira "um ponto zero ponto um".
  - Intervalos: "10-20" vira "dez a vinte".
  - Telefone, CEP e códigos com zero à esquerda são lidos algarismo por algarismo.
  - Números grudados em letras são separados: "MP3" vira "MP três".

Para mudar o nome de alguma letra, edite a tabela `LETTERS` nesse arquivo.

## Aumento especial de velocidade

É a mesma caixa "Aumento especial de velocidade" de outras vozes do NVDA. Ela fica no diálogo de voz e no anel de configurações (NVDA+Ctrl+setas).

- **Desligado:** abaixo de 50, o modelo fala mais devagar. De 50 a 100, a fala acelera até 2x, sem distorcer.
- **Ligado:** o modelo fala no máximo que ainda soa natural, e o áudio é acelerado **sem mudar o tom**, de 1x (velocidade 0) até 4x (velocidade 100). A voz não fica fina.

A faixa está em `_speedParams()`, no driver. Para ir além de 4x, aumente o `3.0`. O limite de aceleração do próprio modelo é `MODEL_FAST_LIMIT` (-0,15); valores mais negativos causam distorção.

## Configurações de desempenho (NVDA+Ctrl+V)

| Opção | O que faz | Padrão |
|---|---|---|
| **Perfil de desempenho** | Ajusta tudo de uma vez: Máximo desempenho, Rápido, Equilibrado, Qualidade máxima ou Economia de energia. Mudar qualquer opção abaixo troca o perfil para "Personalizado". | Equilibrado |
| **Processadores lógicos** | Quantos núcleos da CPU o Phonon usa. Mais núcleos geram mais rápido, mas competem com outros programas. Em PCs com 4 núcleos ou menos, "Automático" costuma ser o melhor. | Automático |
| **Desempenho do modelo** | Ultrarrápido (q4k), Equilibrado (q8) ou Máxima qualidade (f32). Ultrarrápido e Máxima qualidade precisam dos arquivos extras, que o `build.bat` oferece baixar. Se um modo não carregar, ele some da lista e o add-on volta para o Equilibrado. | Equilibrado |
| **Prioridade do processo de voz** | "Acima do normal" ou "Alta" fazem o Windows atender a voz primeiro quando o PC está ocupado (compilando, jogando, com muitas abas abertas). | Acima do normal |
| **Buffer antes de falar (anti-engasgo)** | Junta um pouco de áudio antes de tocar. No modo "Automático", o add-on mede a velocidade do PC: se ele gera mais devagar que o tempo real, segura o suficiente para a frase não engasgar; se gera rápido, segura só ~120 ms. | Automático |
| **Cortar silêncio no início da fala** | Descarta o silêncio que o modelo gera antes da primeira sílaba, para a fala começar mais cedo. | Ligado |
| **Dividir textos longos em frases** | Em textos com mais de 220 caracteres, a primeira frase começa a tocar sem esperar o resto. | Ligado |

Mudar os processadores ou o desempenho do modelo reinicia o processo de voz, o que leva menos de um segundo. As outras opções valem na hora.

O runtime do Phonon tem a opção de núcleos (`--threads`), mas a documentação não confirma como ela funciona no Python. O add-on tenta aplicar e registra o resultado no log do NVDA, na linha "Phonon PT pronto: ... threads aplicados=...". Se aparecer `None`, essa versão do `ptts` ignorou a escolha.

## Compilar (no Windows)

1. Instale o **Python 64 bits** (3.9 ou mais novo) de python.org, marcando **"Add python.exe to PATH"**.
2. Abra o Prompt de Comando na pasta `phononPT` e rode `build.bat`.
3. O script coloca o modelo dentro do pacote, de um destes jeitos:
   - se você já baixou o modelo antes (em `%APPDATA%\nvda\phononPT\model`), ele copia de lá;
   - se não, pede o seu token do Hugging Face **uma vez**, só para baixar. O token **não** fica salvo no add-on. Antes, aceite os termos em huggingface.co/gradium/phonon-40m-pt.
4. O script compila o programa de voz, faz um teste (o áudio fica em `build\teste.wav`) e gera `phononPT-1.0.1.nvda-addon`.

Para usar arquivos de modelo que você já tem em outra pasta, copie o conteúdo dela para `addon\synthDrivers\phononPT\model\` antes de rodar o `build.bat`. A pasta precisa ter `config.json`, `tokenizer.json`, o arquivo de pesos e a pasta `voices`.

## Instalar e usar

1. Abra o `.nvda-addon` para instalar e reinicie o NVDA.
2. Aperte **NVDA+Ctrl+S** e escolha **Phonon PT (vozes neurais)**.

## Importar a sua própria voz

1. Em studio.gradium.ai, clone uma voz a partir de uma gravação (cerca de 10 segundos de fala limpa) ou crie uma em Voice Design.
2. No menu ⋮ da voz, escolha **Download for Phonon** para baixar um arquivo `.safetensors`.
3. No NVDA, vá em **Ferramentas > Phonon PT > Importar voz**.

As vozes importadas ficam em `%APPDATA%\nvda\phononPT\voices`, fora do add-on, e continuam lá quando você atualiza o add-on. Clone uma voz só com o consentimento de quem fala.

## Licença

O modelo e as vozes são da Gradium, sob **CC BY-NC 4.0**: o add-on pode ser compartilhado de graça, mas não vendido. Os créditos estão em `LICENCA_MODELO.txt`.

## Problemas

- **Voz engasgando ("pi... co... tando"):** o PC está gerando mais devagar que o tempo real. O `host.log` mostra a velocidade de cada fala ("= 0.80x tempo real"); abaixo de 1x, engasga. Deixe o buffer em "Automático" ou "Frase inteira", escolha o perfil "Rápido" ou o modo "Ultrarrápido (q4k)" ou aumente os processadores lógicos.

- **Erro ao iniciar:** veja `%APPDATA%\nvda\phononPT\host.log`.
- **Teste fora do NVDA:** na pasta do projeto, rode
  `addon\synthDrivers\phononPT\host\phonon_host\phonon_host.exe --model addon\synthDrivers\phononPT\model --say "Olá." -o teste.wav`
  O comando também lista as vozes carregadas.
- **Velocidade:** a faixa está em `_delta()`, no driver. O valor 50 é a velocidade natural, e o padrão vai de +0,5 (mais lento) a -0,5 (mais rápido).
