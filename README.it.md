# Live Recording Editor

*[English version](README.md)*

Versione 1.9.0 · software open source (licenza MIT) · © 2026 CrossRoad LAB

Editor per il mix delle registrazioni multitraccia dei concerti. Il template predefinito è la
"Scheda tecnica di mixaggio" (panning, volumi, EQ e compressori per batteria, basso, chitarre,
tastiera e voci).

![Mixer](docs/screenshots/mixer.png)

## Avvio

**Installare** (dalla pagina [Releases](../../releases))
- **Windows:** `Live-Recording-Editor-<versione>-Windows-Setup.exe` installa l'app in Programmi, con la
  voce nel menu Start, l'icona sul desktop (facoltativa), i progetti `.lrep` che si aprono con doppio
  clic e il disinstallatore. `…-Windows-Portable.exe` è la stessa app in un unico file, senza installare.
- **Mac:** `…-Mac-AppleSilicon.pkg` (M1/M2/M3/M4) o `…-Mac-Intel.pkg` installa l'app in Applicazioni. Il
  `.dmg` contiene la stessa app da trascinare a mano in Applicazioni. L'app non è firmata da Apple: se
  macOS la blocca, Impostazioni di Sistema > Privacy e sicurezza > Apri comunque.

**Aggiornamenti:** qualche secondo dopo l'avvio l'app chiede a GitHub se c'è una versione più nuova
(una sola richiesta all'API pubblica di GitHub, non viene inviato niente; si disattiva nelle
Preferenze, e CERCA AGGIORNAMENTI, nelle Preferenze e nel menu FILE, controlla subito). Se c'è, mostra le novità e con AGGIORNA
ORA la scarica: l'installer di Windows e il `.pkg` per Mac chiudono l'app, la aggiornano al suo posto e
lasciano impostazioni e registrazioni come sono. La versione portatile scarica il nuovo `.exe` nella
cartella Download.

**Dal codice sorgente**

**Windows:** doppio clic su `run.bat`. La prima volta crea l'ambiente `.venv` e installa le
dipendenze (serve Python 3.10 o superiore, da python.org).

**macOS / Linux:** `./run.sh`

**Eseguibile Windows (.exe):** `build_exe.bat` crea un unico file
`dist\Live Recording Editor.exe`. `build_exe_folder.bat` crea invece la versione a cartella, che si avvia più in fretta.

**Installer per Windows:** `build_installer.bat` costruisce la versione a cartella e la impacchetta in
`dist\Live-Recording-Editor-<versione>-Windows-Setup.exe` con [Inno Setup 6.3+](https://jrsoftware.org/isdl.php)
(gratuito; lo script è `installer\windows.iss`).

**App per Mac (.app + .dmg):** sul Mac, doppio clic su `build_mac_app.command` (oppure da Terminale
`bash build_mac_app.command`). Serve Python 3.10 o superiore (python.org o `brew install python@3.12`).
Crea `dist/Live Recording Editor.app`, un `.dmg` da distribuire e un installer `.pkg`, per l'architettura
del Mac usato (Apple Silicon o Intel). L'app chiede il permesso del microfono alla prima registrazione e apre i
progetti `.lrep` con doppio clic nel Finder. Non essendo firmata da Apple, su un altro Mac al primo
avvio serve tasto destro > Apri. Su Mac i mixer USB (X32, Qu/SQ/CQ, Signature, Ui24R...) di solito
non richiedono driver: compaiono come dispositivi Core Audio.

A mano: `pip install -r requirements.txt` e poi `python main.py [file audio...]`

## Flusso di lavoro

1. **FILE > Aggiungi tracce** (Ctrl+I), oppure trascina i file nella finestra: WAV, FLAC, AIFF, OGG, MP3.
   Ogni file diventa una traccia. Il tag dello strumento viene riconosciuto dal nome
   (kick/cassa, snare/rullante, oh l/r, tom, floor, bass/basso, gtr/chitarra, keys/tastiera,
   vox/voce, coro…) e puoi cambiarlo dal menu della strip.
2. **1 ANALIZZA**: per ogni traccia misura picco, picco robusto, RMS, loudness (LUFS,
   BS.1770), loudness range (LRA), crest factor, rumore di fondo, clip e offset DC.
   Segnala dove serve il compressore: il badge **COMP!** arancione vuol dire consigliato.
   - Voce principale e cori: sempre, come da scheda.
   - Basso, chitarre, tastiera e batteria: quando la dinamica (LRA) supera la soglia del
     gruppo, oppure quando i picchi sono molto alti rispetto alla media.
   - Overhead: solo con dinamica molto ampia, e leggerissimo (sono l'ambiente).
3. **2 NORMALIZZA**: porta ogni traccia allo stesso picco (0 dBFS di default). La modalità
   "picco robusto" ignora i colpi isolati (microfono urtato, click) tipici dei live.
4. **3 MIX AUTO**: applica la scheda:
   - fader al centro dell'intervallo del meter;
   - pan (chitarre in modalità HARD 100/100 o CLUB 80/100);
   - EQ di base;
   - tastiera stereo stretta al 50%;
   - compressori dove servono, con soglia, ratio, attack, release e makeup ricavati dall'analisi;
   - master regolato perché il picco del mix stia a -4.5 dBFS (la scheda chiede tra -6 e -3).

   **Compressore per strumento.** Ratio, attack e release partono dal centro dei valori di ogni
   strumento (punti di partenza rock/punk/live); la soglia viene calcolata sulla tua registrazione
   perché nelle parti forti la riduzione sia quella dell'obiettivo:

   | Strumento | Ratio | Attack | Release | Riduzione obiettivo |
   |---|---|---|---|---|
   | Cassa | 4–6:1 | 15–30 ms | 50–100 ms | 3–6 dB |
   | Rullante | 4–6:1 | 10–20 ms | 50–120 ms | 3–6 dB |
   | Overhead | 2–3:1 | 10–20 ms | 100–200 ms | 1–3 dB |
   | Tom / Timpano | 3–4:1 | 15–25 ms | 100–150 ms | 2–4 dB |
   | Basso | 4–8:1 | 10–20 ms | 80–150 ms | 4–8 dB |
   | Chitarre distorte | 2–3:1 | 15–30 ms | 100–150 ms | 1–3 dB (o nessuna) |
   | Tastiera (stereo) | 2–3:1 | 10–20 ms | 150–250 ms | 2–4 dB |
   | Voce principale | 4–6:1 | 5–10 ms | 50–100 ms | 4–8 dB |
   | Cori | 5–8:1 | 3–8 ms | 50–100 ms | 5–8 dB |

   Questi valori vengono preparati su ogni traccia, anche dove il compressore resta spento: accendendo
   COMP a mano si trovano già quelli giusti per lo strumento. Il pannello del compressore mostra gli
   intervalli della guida. Prima EQ, poi compressore: il compressore "sente" il segnale dopo il filtro
   passa-alto della scheda, così i rimbombi non lo fanno lavorare a vuoto.

   Se salti i passi 1 e 2, MIX AUTO li esegue da solo.
5. Rifinitura a mano. Su ogni strip trovi fader volume, pan, mute, solo e polarità (Ø). Selezionando una strip,
   nel pannello in basso trovi:
   - l'EQ grafico a 10 bande (±12 dB, passi da 0.5 dB) con la curva di risposta;
   - il compressore, con riduzione di guadagno visibile in tempo reale;
   - la normalizzazione manuale, la larghezza stereo e il drive.
6. **ESPORTA**:
   - formati: WAV 16/24 bit, FLAC 16/24 bit, MP3 128/256/320 kbps;
   - contenuto: traccia unica mixata, tracce singole processate, o entrambe.
     Le tracce singole includono pan e master, quindi sommate ridanno il mix.

## Registrazione (tasto REC o F4)

![Registrazione](docs/screenshots/rec.png)

Registra il concerto direttamente dal mixer digitale o dalla scheda audio, una traccia per ingresso.

- **Rilevamento**: all'apertura della schermata vengono elencati tutti i dispositivi di ingresso, raggruppati per driver
  (ASIO, WASAPI, MME). I mixer e le schede note (Soundcraft, Behringer X32/XR, Midas, Allen & Heath,
  Yamaha, PreSonus, Focusrite, MOTU, RME, Zoom, Tascam...) sono segnati con ★ e scelti per primi.
  Se colleghi il mixer dopo, premi **RILEVA DISPOSITIVI**.
- **ASIO**: attivo in automatico su Windows quando c'e' il driver ASIO di un mixer o di una scheda audio
  (PREFERENZE > AUDIO: solo driver di mixer e schede / tutti / disattivato). Usa il driver ASIO del produttore
  quando c'e' (es. *Soundcraft USB Audio ASIO* per la Signature MTK): e' l'unico modo per avere tutti i canali.
  **ASIO4ALL** serve solo per schede senza driver ASIO proprio; con WASAPI/MME spesso si vedono solo 2 canali.
  Gli ASIO generici (ASIO4ALL, Realtek ASIO...) prendono la scheda del PC in esclusiva e zittiscono l'audio di
  Windows mentre sono aperti: non vengono mai scelti da soli e si aprono solo premendo REC. WDM-KS non viene
  mostrato per lo stesso motivo.
- **Ingressi**: per ogni canale c'e' la casella per armarlo, nome, strumento (lo stesso tag del mixer, con pan e
  impostazioni del template), meter con picco e CLIP. Ogni ingresso diventa un file mono: una tastiera
  con due uscite (L/R) diventa due tracce.
- **Soundcraft Ui24R**: i canali USB 1-10 sono Main L/R e Aux 1-8 del mixer (mix processati, in ritardo
  di qualche ms), gli ingressi 1-22 sono sui canali USB 11-32. Le righe si chiamano MAIN L, MAIN R,
  AUX 1-8, IN 01-22, ARMA TUTTI arma solo gli ingressi e REC avvisa prima di registrare un mix insieme
  ai microfoni.
  Nomi e scelte vengono ricordati per ogni dispositivo.
- **ELIMINA CLIP** ripara le tracce registrate che hanno clippato: ricostruisce i picchi tagliati (in una
  copia, vedi *Elimina clip* più sotto) e spegne le spie CLIP e i segni rossi sulla forma d'onda. Funziona
  sia con le tracce caricate nel progetto sia senza; se poi continui la registrazione con REC, prosegue nei
  file riparati. Durante la registrazione spegne solo le spie.
- **ELIMINA TRACCIA**: clic sul numero IN (o sulla forma d'onda) di un canale registrato per selezionarlo,
  poi ELIMINA TRACCIA. Dopo la conferma il file registrato va nel Cestino, la sua forma d'onda sparisce e
  avanzamento e livello tornano a zero (il meter torna se riarmi l'ingresso), la traccia viene tolta dal progetto e l'ingresso viene disarmato, così REC può ancora continuare la registrazione con le altre tracce.
- **Forma d'onda**: durante la registrazione ogni ingresso mostra la sua forma d'onda che si compone man mano
  (scala in dB, cosi' si vedono bene anche i canali bassi; giallo sopra -6 dBFS, rosso dove clippa).
  La finestra parte da 1 minuto e raddoppia quando si riempie, quindi si vede sempre tutto il concerto.
  I canali non armati sono in grigio. Dopo lo STOP resta visibile fino alla registrazione successiva.
- **Qualita'**: 44.1 / 48 / 88.2 / 96 kHz (solo quelle supportate dal dispositivo), 16 / 24 bit / 32 bit float,
  WAV (consigliato) o FLAC.
- **Destinazione**: cartella + nome sessione (data e ora in automatico). I file sono `01 Kick.wav`, `02 Snare.wav`...
  e non vengono mai sovrascritti. Sono indicati spazio libero e autonomia residua.
- **Sicurezza**: la scrittura su disco avviene in un thread separato con buffer ampio e i file vengono salvati
  periodicamente: in caso di blackout si perde al massimo qualche secondo. Le interruzioni dell'audio vengono contate.
  Se il disco non sta al passo per 2 minuti o una scrittura fallisce, la registrazione si ferma in modo
  pulito e i file restano validi. I file WAV oltre i 4 GB diventano automaticamente RF64.
  I WAV registrati hanno un'intestazione classica che tutti i programmi audio aprono; FILE > RIPARA WAV
  REGISTRATI corregge le registrazioni fatte con le versioni precedenti. `registrazione.log` nella cartella della sessione annota avvio, stop, errori e una riga di stato al minuto. Se l'interfaccia smette di rispondere per
  20 secondi, `blocchi.log` nella cartella delle registrazioni annota dove si era fermato il programma.
  La registrazione continua anche se passi a MIXER/EDITOR; la barra spaziatrice non ha effetto nella schermata REC.
- **Registro dispositivi automatico**: a ogni rilevamento l'app aggiorna `dispositivi.txt` (e `dispositivi.json`)
  nella cartella delle registrazioni: sistema, versione PortAudio, ASIO attivo, e per ogni scheda/mixer mai visto
  driver, nome esatto, ingressi, frequenze supportate, quando e' stato visto e l'ultimo errore. Utile per il supporto.
- **Dopo lo STOP** le tracce entrano nel progetto (o, se c'e' gia' un progetto aperto, puoi scegliere nuovo progetto /
  aggiungi / non caricare) e il progetto `.lrep` viene salvato nella cartella della sessione. La schermata
  REC resta aperta, pronta per continuare; le tracce le trovi in MIXER ed EDITOR.
- **STOP e poi di nuovo REC** continua la stessa registrazione dal punto in cui si era fermata: stessi file,
  il tempo e la forma d'onda proseguono e le tracce già nel progetto si allungano. **NUOVA SESSIONE**
  riparte da zero con file nuovi. Se cambi ingressi armati, qualità o dispositivo, REC inizia una
  registrazione nuova (si può continuare con il WAV; i file FLAC non si possono riaprire per aggiungere audio).

## Editor (tasto EDITOR o F2)

![Editor](docs/screenshots/editor.png)

Le tracce sono una sotto l'altra sulla stessa linea del tempo, come in Audacity. Il montaggio è
**non distruttivo**: i file originali non vengono mai toccati. Mixer, mastering (con AGGIORNA MIX)
ed export usano subito l'audio montato.

**Strumenti**

| Comando | Cosa fa |
|---|---|
| Trascina sulle tracce | Seleziona un intervallo; trascinando in verticale includi più tracce |
| Maiusc+clic | Estende la selezione |
| Doppio clic sulla forma d'onda | Seleziona l'intera traccia o la clip |
| Clic sul righello | Sposta la testina di riproduzione |
| **ELIMINA** (Canc) | Toglie la selezione e richiude lo spazio |
| **SILENZIO** (Ctrl+L) | Sostituisce la selezione con silenzio |
| **RITAGLIA** (Ctrl+T) | Tiene solo la selezione, senza perdere la sincronia |
| **DIVIDI** (Ctrl+B) | Divide le tracce nel punto del cursore, o ai bordi della selezione, in clip separate |
| **SPOSTA** | Trascina una traccia nel tempo; se è divisa, sposta solo la clip sotto il mouse, dentro lo spazio vuoto, senza coprire altro audio |
| **ALLINEA AUTO** | Allinea le altre tracce alla traccia selezionata, vedi sotto |
| **IN FASE** | Mette in fase i microfoni della stessa sorgente (ritardo + polarità), vedi sotto |
| **ELIMINA CLIP** | Ricostruisce i picchi tagliati dalla saturazione nelle tracce selezionate, o in tutte, vedi sotto |
| **ANNULLA / RIPETI** (Ctrl+Z / Ctrl+Y) | Fino a 100 passi |
| Doppio clic sul nome | Rinomina la traccia, anche nel mixer |

**SU TUTTE LE TRACCE** è attivo di default: i tagli valgono per tutte le tracce, così restano
sincronizzate. Toglilo per modificare solo le tracce selezionate.

**ALLINEA AUTO** cerca lo spostamento entro ±30 secondi con una cross-correlazione, precisa al
campione. Mostra ritardo e confidenza per ogni traccia. Sono preselezionati solo gli spostamenti
oltre 20 ms, cioè registratori partiti in momenti diversi. Sotto quella soglia di solito è il
ritardo acustico tra microfoni, che fa parte del suono.

**ELIMINA CLIP** ripara il clipping digitale: quando un ingresso satura, il convertitore spiana i picchi
(più campioni di fila al valore massimo). Ogni tratto spianato viene ricostruito dai campioni sani prima e
dopo, ridisegnando il picco tagliato. Vengono toccati solo i tratti piatti in cima alla traccia: il picco
arrotondato di una nota grave non viene scambiato per clip, e il resto dell'audio resta identico.
È **non distruttivo**: il risultato viene scritto accanto all'originale come `<nome> declip.wav`
(32 bit float, così i picchi ricostruiti sopra 0 dBFS si conservano), la traccia passa a quel file e
ANNULLA (Ctrl+Z) torna all'originale. Le clip brevi (fino a qualche millisecondo) si riparano molto bene;
una saturazione lunga e pesante si attenua ma non si recupera del tutto. Nella schermata REC lo stesso tasto ripara
le tracce dell'ultima registrazione che hanno clippato.

**IN FASE** si occupa proprio di quei piccoli ritardi. Due microfoni sulla stessa sorgente a distanze
diverse arrivano sfasati di qualche millisecondo (34 cm = 1 ms), a volte con polarità opposta
(rullante sotto, cassa dentro/fuori): sommati si cancellano a certe frequenze e il suono si svuota. Per
ogni traccia cerca, entro ±20 ms dal riferimento, lo spostamento e la polarità con cui somma meglio, e
mostra la correlazione prima e dopo. Il riferimento sono gli overhead (o la traccia selezionata); cassa,
rullante e tom sono preselezionati rispetto agli overhead, il basso DI rispetto all'ampli. La differenza
di tempo tra overhead sinistro e destro è l'immagine stereo e non viene toccata. Tutto si annulla con
Ctrl+Z. La polarità si può invertire anche a mano con il tasto **Ø** nella striscia del mixer o
nell'intestazione della traccia.

<img src="docs/screenshots/phase.png" width="620" alt="In fase">

**Zoom e scorrimento**
- Ctrl+rotella o i tasti − e + per lo zoom; Ctrl+1 / Ctrl+3 per avvicinare e allontanare;
- SEL (Ctrl+E) fa lo zoom sulla selezione, TUTTO (Ctrl+F) mostra l'intero progetto;
- Maiusc+rotella scorre in orizzontale;
- ↕− e ↕+ cambiano l'altezza delle corsie;
- con lo zoom massimo si vedono i singoli campioni.

Tagli, spostamenti e nomi vengono salvati nel progetto `.lrep`.

**Aprire i progetti con un doppio clic:** al primo avvio il programma associa i file `.lrep` a sé
stesso su Windows, solo per il tuo utente e senza permessi di amministratore. Da quel momento i
progetti hanno l'icona del programma e si aprono con un doppio clic. Se sposti l'exe,
l'associazione si aggiorna al successivo avvio.

## Mastering (tasto MASTER o F3)

![Mastering](docs/screenshots/master.png)

Il tasto **MASTER**, accanto a MIXER ed EDITOR, apre la schermata di mastering nella stessa finestra.
La prima volta crea la traccia stereo mixata con le regolazioni attuali; poi AGGIORNA MIX la ricrea
dopo le modifiche. La schermata è organizzata da sinistra a destra come la catena della guida:

1. **Pulizia e stereo.** Passa-alto 25–30 Hz, bassi mono (passa-alto sul Side, 100–120 Hz),
   larghezza stereo, correlation meter.
2. **EQ grafico.** 10 bande ±6 dB a passi di 0,25 dB, con curva di risposta e spettro dal vivo.
   **AUTO EQ** corregge verso una curva "band completa", oppure verso la traccia caricata con
   **REFERENCE**, con al massimo ±2 dB. Oltre ±3 dB la banda diventa arancione: è il caso in cui
   la guida consiglia di tornare al mix.
3. **Glue e saturazione.** Compressore bus 2:1, attack 25 ms, release 80 ms, sidechain HPF 90 Hz,
   indicatore di riduzione; saturazione a nastro; soft clip prima del limiter.
4. **Limiter e loudness.**
   - preset per genere (vedi sotto), che impostano anche il target LUFS;
   - ceiling in dBTP;
   - guadagno automatico verso il target;
   - meter momentary, short-term, integrato, true peak e LRA;
   - anteprima di quanto ogni piattaforma abbasserà il brano.

**Preset per genere:** Rock, Metal/Hardcore, Punk/Garage, Pop, Indie/Alternative, Hip-hop/Trap,
Elettronica/EDM, Reggae/Ska, Jazz/Blues, Acustico/Folk, Classica, Live naturale.
Ogni preset imposta:
- target LUFS;
- compressore glue (ratio, attack, release e riduzione voluta);
- saturazione, soft clip, larghezza stereo e bassi mono;
- la curva usata dall'AUTO EQ.

La soglia del compressore e l'EQ vengono calcolati sul tuo mix. I valori sono punti di partenza.

**AUTO MASTER** imposta l'intera catena secondo il preset scelto e raggiunge il target LUFS. **A/B** confronta mix e master
allo stesso volume percepito.

**ESPORTA MASTER** produce:

| Destinazione | Formato |
|---|---|
| Streaming | WAV 24 bit, -1 dBTP |
| Download | WAV 24 bit + 16 bit con dither |
| CD | 16 bit / 44,1 kHz con dither, -0,3 dBTP |
| Vinile | -12 LUFS, bassi mono sotto 150 Hz |
| MP3 | 320 kbps |

Opzioni: 150 ms di silenzio iniziale, fade in e fade out.

Ogni file viene controllato: se il true peak supera il limite, viene rifatto con più margine.
Alla fine c'è un rapporto di controllo qualità con LUFS, true peak e silenzio iniziale.

**Riproduzione:** Spazio = play/pausa, Home = stop. Clic sulla forma d'onda per spostarti.
Fader, pan, EQ e compressore si sentono subito durante l'ascolto.

**Ordine e rimozione dei canali:** i tasti ◀ ▶ sotto il nome spostano il canale; in alternativa
trascinalo con il mouse prendendolo dal nome o dalla maniglia ⠿. Il tasto ✕ rimuove la traccia
dopo una conferma. L'ordine vale anche per le tracce singole esportate e viene salvato nel progetto.

**Doppio clic** su fader, pan e bande dell'EQ: torna a 0.

**BI-AMP** (nella scheda del basso): crea la "finta bi-amplificazione" della scheda, cioè una
copia del basso con HPF a 300 Hz e overdrive, mixata più bassa.

**Menu FILE:**

| Voce | Scorciatoia |
|---|---|
| Aggiungi tracce | Ctrl+I |
| Nuovo progetto | Ctrl+N |
| Apri progetto | Ctrl+O |
| Progetti recenti | gli ultimi 10 |
| Salva | Ctrl+S |
| Salva con nome | Ctrl+Shift+S |
| Preferenze | Ctrl+, |
| Esci | Ctrl+Q |

<img src="docs/screenshots/preferences.png" width="480" alt="Preferenze">

**Preferenze:** si aprono al centro della finestra e bloccano le altre schermate finché non le chiudi.
- **Lingua:** italiano, English, español, français, Deutsch, português, русский, 中文, 日本語. Al primo
  avvio il programma usa la lingua di Windows, se è tra queste. Scegli la lingua e premi SALVA: cambia
  subito, senza riavviare. Progetto, ascolto in corso e cronologia di annulla restano come sono.
- **Informazioni:** versione, licenza MIT (open source), © CrossRoad LAB, componenti di terze parti.

**Progetto:** i progetti sono file `.lrep` (JSON). Il progetto contiene i percorsi delle
tracce e tutte le regolazioni; i file audio originali non vengono mai modificati.

## Catena del segnale (per traccia)

normalizzazione → drive → compressore → EQ scheda (HPF + campane) → EQ grafico 10 bande → fader → pan/larghezza → somma → master

## Prestazioni

- **Import:** lettura, forma d'onda e analisi avvengono in un'unica lettura del file, più tracce
  in parallelo. ANALIZZA diventa quindi immediato.
- **Calcolo:** tracce e master vengono elaborati in parallelo su tutti i core. Compressori e
  limiter sono calcolati senza cicli Python, e le bande EQ a 0 dB vengono saltate.
- **Mastering:**
  - la traccia mixata viene creata, analizzata e disegnata in un unico passaggio;
  - le destinazioni di export sono calcolate in parallelo;
  - il limiter controlla già il true peak, quindi di solito basta un solo render per file.

## Note

- Le tracce vengono lette dal disco in streaming, quindi anche concerti di 2 ore e più restano
  leggeri in memoria.
- Se un file ha una frequenza di campionamento diversa dalla prima traccia caricata, viene
  ricampionato una volta in una cartella cache temporanea.
- Esportazione MP3: usa `lameenc`. Se manca, usa `ffmpeg` quando è installato.
- Riproduzione: usa `sounddevice` (PortAudio) sull'uscita audio predefinita del sistema.

## Novità

Vedi [CHANGELOG.it.md](CHANGELOG.it.md).

## Licenza

Il codice sorgente è rilasciato con licenza **MIT** (vedi [LICENSE](LICENSE)).

Gli **eseguibili per Windows** contengono anche l'ASIO SDK di Steinberg (serve per registrare tutti i
canali dei mixer USB), usato con licenza **GNU GPL v3**: nel complesso l'`.exe` per Windows è distribuito
con GPLv3 ([LICENSE-GPL-3.0.txt](LICENSE-GPL-3.0.txt)). Le versioni per Mac e il codice sorgente sono solo MIT.
ASIO è un marchio e un software di Steinberg Media Technologies GmbH.

## Struttura

```
main.py              avvio
lre/templates.py     scheda tecnica: tag, pan, livelli, EQ, regole compressore
lre/dsp.py           biquad, pan, compressore, overdrive, K-weighting, dither
lre/analyzer.py      analisi e raccomandazione del compressore
lre/engine.py        motore di mix, mix automatico, riproduzione in tempo reale
lre/exporter.py      export WAV / FLAC / MP3
lre/mastering.py     catena di mastering, loudness, auto master, export per destinazione
lre/master_player.py ascolto in tempo reale del master
lre/track.py         modello traccia, cache, salvataggio progetto
lre/edl.py           montaggio non distruttivo (elenco di segmenti per traccia)
lre/align.py         allineamento automatico
lre/phase.py         messa in fase (ritardo + polarità)
lre/declip.py        elimina clip (ricostruisce i picchi tagliati)
lre/recorder.py      rilevamento schede audio/mixer, registrazione multitraccia, registro dispositivi
lre/ui/editor.py     schermata editor
lre/ui/record.py     schermata REC
lre/ui/              interfaccia (PySide6)
lre/locales/         traduzioni (generate da tools/)
tools/               sorgenti delle traduzioni e build_tr.py (vedi tools/README.md)
assets/              icona
.github/workflows/   build automatica di exe e dmg su GitHub
```

## Pubblicare una versione (GitHub)

1. Aggiorna `__version__` in `lre/__init__.py` (se non corrisponde al tag il workflow si ferma con un errore) e aggiungi una sezione `## <versione>` in `CHANGELOG.md` e
   `CHANGELOG.it.md`: diventa il testo della Release su GitHub (in inglese, con la versione italiana in
   un riquadro apribile), seguito dalle istruzioni di installazione e dalla nota sulla licenza.
2. `git commit -am "Versione 1.9.0"` e poi `git tag v1.9.0 && git push origin main v1.9.0`
3. GitHub Actions costruisce da solo l'installer per Windows (`…-Windows-Setup.exe`), l'exe portatile
   (`…-Windows-Portable.exe`) e i `.pkg` e `.dmg` per Mac Apple Silicon e Intel, e li allega alla Release.
   Le app già installate trovano da sole la nuova versione. Si può anche lanciare a mano dalla scheda
   **Actions > Build and release > Run workflow** (senza pubblicare: i file restano tra gli Artifacts).

Se fai il primo commit da Windows, rendi eseguibile lo script per Mac:
`git update-index --chmod=+x build_mac_app.command run.sh`
