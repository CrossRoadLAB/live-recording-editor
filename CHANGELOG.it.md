# Novità

*[English version](CHANGELOG.md)*

## 1.9.0

### Nuovo
- **Installer per Windows** (`…-Windows-Setup.exe`): installa l'app in Programmi con la voce nel menu
  Start, l'icona sul desktop (facoltativa), i progetti `.lrep` che si aprono con doppio clic e il
  disinstallatore. Il setup di una versione più nuova aggiorna l'app installata al suo posto,
  lasciando impostazioni e registrazioni. La versione in un unico file resta come
  `…-Windows-Portable.exe`.
- **Installer per Mac** (`…-Mac-AppleSilicon.pkg` / `…-Mac-Intel.pkg`): installa o aggiorna l'app in
  Applicazioni. Il `.dmg` resta disponibile.
- **Aggiornamenti automatici**: qualche secondo dopo l'avvio l'app chiede a GitHub se c'è una versione
  più nuova e mostra le novità. AGGIORNA ORA la scarica e, con l'installer (Windows) o il `.pkg` (Mac),
  chiude l'app, la aggiorna e la riapre. Ci sono anche SALTA QUESTA VERSIONE e PIÙ TARDI, il controllo
  si disattiva nelle Preferenze e FILE > CERCA AGGIORNAMENTI (anche nelle Preferenze) controlla subito. Non interrompe mai
  una registrazione.
- GitHub Actions costruisce installer, exe portatile, `.pkg` e `.dmg` a ogni release.

## 1.8.3

### Corretto
- **I WAV registrati non si aprivano negli altri programmi audio.** Per reggere registrazioni oltre i
  4 GB i file sono scritti come RF64 che diventa WAV, e questo lasciava un'intestazione insolita: un
  chunk JUNK prima di "fmt ", il formato "extensible" anche per i file mono, un chunk "fact" inutile (e
  un chunk "PAD " dopo una ripresa). Lo standard lo permette, ma molti lettori e programmi lo
  rifiutano. Allo STOP l'intestazione ora viene riscritta in forma classica (prima "fmt ", PCM o float
  semplice): cambiano solo i primi ~100 byte e l'audio resta dov'è, quindi è istantaneo anche su file
  di ore. I file oltre i 4 GB restano RF64.
- Le registrazioni interrotte da un crash avevano lunghezza zero nell'intestazione e sembravano vuote:
  ora la lunghezza viene ricavata dal file stesso.

### Nuovo
- **FILE > RIPARA WAV REGISTRATI**: corregge l'intestazione di tutti i WAV di una cartella
  (registrazioni fatte con le versioni precedenti o interrotte). Anche le tracce aperte in un progetto
  vengono corrette in automatico.

## 1.8.2

### Corretto
- **Le registrazioni lunghe (qualche ora) potevano bloccare l'app.** Tre cause, tutte risolte:
  - la forma d'onda dal vivo veniva ricalcolata dall'inizio della registrazione più volte al secondo:
    dopo ore su molti canali toglieva sempre più CPU alla scrittura dell'audio; ora si aggiorna solo
    con la parte nuova (a 3 ore su 32 canali: da circa 14 ms a 0,1 ms per aggiornamento);
  - l'audio veniva scritto su disco in centinaia di pezzetti al secondo (uno per ogni buffer ASIO, per
    ogni file); ora viene scritto a blocchi di mezzo secondo, con circa un terzo della CPU;
  - se il disco non stava al passo, l'audio in attesa di essere scritto si accumulava in memoria fino a
    bloccare il computer.
- Se il disco non sta al passo per 2 minuti, o una scrittura fallisce (disco pieno, unità scollegata), la
  registrazione ora **si ferma in modo pulito** con un messaggio: i file registrati fino a quel momento
  sono salvati e validi.
- I file WAV oltre i 4 GB (registrazioni molto lunghe o a 32 bit float) non si rompono più:
  diventano automaticamente RF64 (il WAV per i file grandi); sotto i 4 GB restano normali WAV.
- Dopo NUOVA SESSIONE la forma d'onda poteva riusare calcoli della sessione precedente.
- Più sessioni di fila con molti canali (es. 32): dopo lo STOP l'app carica e analizza le tracce
  appena registrate, operazione che con ore di audio richiede minuti e usa molto il disco. Se intanto
  partiva la sessione successiva, registrazione e analisi si contendevano il disco. Ora caricamento e
  analisi si mettono in pausa da soli durante la registrazione e riprendono allo STOP. Le tracce
  registrate mentre è ancora in corso un caricamento precedente aspettano il loro turno invece di
  andare perse.

### Nuovo
- `blocchi.log` nella cartella delle registrazioni: se l'interfaccia non risponde per 20 secondi, l'app
  scrive dove si trovava in quel momento ogni parte del programma, insieme agli ultimi eventi di
  registrazione. Non cambia il funzionamento dell'app: serve a trovare la causa di un blocco.
- `registrazione.log` nella cartella della sessione: avvio, stop, errori e una riga di stato al minuto
  (tempo, audio in attesa di scrittura, interruzioni, memoria usata), per capire la causa se qualcosa
  va storto.

### Modificato
- REC con il **Soundcraft Ui24R**: i 32 canali USB non sono tutti ingressi. I canali 1-10 portano Main
  L/R e Aux 1-8 del mixer (mix già processati dal DSP, in ritardo di qualche ms), gli ingressi 1-22
  sono sui canali 11-32. Ora le righe si chiamano **MAIN L, MAIN R, AUX 1-8, IN 01-22** (anche nei
  nomi dei file), Main e Aux sono in corsivo, ARMA TUTTI arma solo gli ingressi e REC avvisa se Main o
  Aux sono armati insieme agli ingressi (registrati con i microfoni fanno suonare il mix sfasato).
- REC: tolta la casella **ST** che univa due ingressi in un file stereo. Ogni ingresso ora viene sempre
  registrato in un file mono a sé: una tastiera con due uscite (L/R) diventa due tracce separate, da
  aprire a sinistra e a destra nel mixer.

## 1.8.1

### Nuovo
- **La registrazione continua dopo lo STOP**: premendo di nuovo REC si prosegue la stessa registrazione
  dal punto in cui si era fermata (stessi file, il tempo e la forma d'onda proseguono) e le tracce già
  nel progetto si allungano. **NUOVA SESSIONE** riparte da zero con file nuovi. Funziona con il WAV; con
  il FLAC, o dopo aver cambiato ingressi, qualità o dispositivo, REC inizia una registrazione nuova e la
  schermata lo segnala.
- **ELIMINA CLIP** (editor e schermata REC): ricostruisce i picchi tagliati dal clipping digitale.
  Vengono toccati solo i tratti piatti in cima alla traccia; il resto dell'audio resta identico. Non
  distruttivo: scrive `<nome> declip.wav` accanto all'originale e ANNULLA torna all'originale.
- Nella schermata REC **ELIMINA CLIP sostituisce AZZERA CLIP**: un solo tasto ripara le tracce registrate
  che hanno clippato (caricate nel progetto o no) e spegne spie CLIP e segni rossi; durante la
  registrazione spegne solo le spie. Continuando la registrazione dopo la riparazione si prosegue nei file
  riparati.
- Dopo lo STOP l'app **resta nella schermata REC** invece di passare al mixer.
- **ELIMINA TRACCIA** nella schermata REC: seleziona un canale registrato (clic sul numero IN o sulla
  forma d'onda) ed elimina il suo file. Dopo la conferma il file va nel Cestino, la sua forma d'onda
  sparisce, avanzamento e livello tornano a zero, la traccia viene tolta dal progetto e l'ingresso viene disarmato,
  così la registrazione può continuare con le altre tracce.
- Le note delle release ora vengono prese da questo file.

### Corretto
- Le spie CLIP, i valori di picco e i segni rossi ora si spengono davvero, anche con l'ingresso chiuso
  (dopo lo STOP o con un driver ASIO generico).
- I canali registrati senza nome venivano salvati tutti come `01 CH.wav`, `02 CH.wav`...: ora il nome del
  file contiene il numero dell'ingresso (`01 CH 01.wav`).
- Le barre dei tasti non tagliano più le scritte (per esempio "SU TUTTE LE TRACCE" e "ONDA NORMALIZZATA"
  nell'editor, i tasti del mixer sugli schermi da 1366 pixel): quando lo spazio non basta, la barra
  dell'editor e quella in alto vanno su una seconda riga.
- Il tasto della cartella nella schermata REC mostrava solo un punto.

## 1.8.0

Prima versione pubblica.

### Registrazione (REC)
- Registrazione multitraccia da mixer digitali e schede audio, con rilevamento automatico dei
  dispositivi (Soundcraft, Behringer/Midas, Allen & Heath, Yamaha, PreSonus, Zoom...). Scegli gli
  ingressi, dai a ogni canale nome e strumento, unisci le coppie stereo.
- Qualità 44.1–96 kHz, 16/24 bit o 32 bit float, WAV o FLAC; cartella di destinazione e nome della
  sessione, con spazio libero e autonomia.
- Forma d'onda dal vivo per ogni ingresso, meter con picco e spie CLIP.
- Scrittura su disco sicura (thread separato, salvataggi periodici) e conteggio delle interruzioni; la
  registrazione continua nelle altre schermate. Allo STOP le tracce entrano nel progetto.
- ASIO su Windows solo se c'è il driver ASIO di un mixer o di una scheda: i driver generici (ASIO4ALL,
  Realtek ASIO) non vengono mai aperti da soli, così cuffie e casse del PC continuano a funzionare.
- Registro automatico dei dispositivi (`dispositivi.txt`) per l'assistenza.

### Mixer
- Scheda di mixaggio per band live: pan, livelli, EQ e apertura stereo per strumento, MIX AUTO.
- **Compressore per strumento** (cassa, rullante, overhead, tom, basso, chitarre distorte, tastiera,
  voce principale, cori): ratio, attack, release e riduzione obiettivo; la soglia viene calcolata sulla
  registrazione. Prima EQ, poi compressore.
- Tasto **Ø** (polarità) su ogni striscia.
- Esportazione WAV 16/24, FLAC, MP3 128/256/320, come mix unico o tracce singole.

### Editor
- Montaggio non distruttivo: elimina, silenzio, ritaglia, dividi in clip, sposta, allinea auto,
  annulla/ripeti.
- **IN FASE**: mette in fase i microfoni della stessa sorgente (batteria con gli overhead, rullante
  sopra/sotto, basso DI/ampli), con ritardi sotto il millisecondo e polarità.

### Mastering
- Catena di mastering con EQ grafico (automatico o manuale), compressore di gruppo, saturazione e
  limiter true peak; 12 preset per genere, AUTO MASTER, confronto A/B allo stesso volume, traccia di
  riferimento.
- Esportazione per streaming, download, CD, vinile e MP3 con rapporto di qualità.

### Altro
- Interfaccia in 9 lingue (italiano, inglese, spagnolo, francese, tedesco, portoghese, russo, cinese,
  giapponese), cambiabile senza riavviare.
- `.exe` per Windows e `.dmg` per Mac (Apple Silicon e Intel); i progetti `.lrep` si aprono con doppio clic.
