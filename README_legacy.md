# Segnali Nasdaq

Scanner su circa 270 titoli liquidi: il Nasdaq-100 più altri titoli di Nasdaq e NYSE (lista `EXTRA` in `scanner.py`) con **due strategie indipendenti**, notifiche su Android e Windows e dashboard
con il grafico delle performance. Costi eToro e tasse italiane (26%) sono inclusi.

| Strategia | Orizzonte | Titolo notifica |
|-----------|-----------|-----------------|
| **Breakout** | fino a ~4 settimane (20 giorni di borsa) | `[BREAKOUT] COMPRA XXX` |
| **Rimbalzo** | massimo 1 settimana (5 giorni di borsa) | `[RIMBALZO] COMPRA XXX` |

Le due strategie hanno parametri, segnali e statistiche separati. Nella dashboard trovi i pulsanti
**Tutte / Breakout / Rimbalzo**. Un titolo già aperto (o in attesa) in una strategia non viene
riproposto dall'altra.

## 1. Notifiche (2 minuti)
1. Installa l'app **ntfy** su Android (Play Store) e, su Windows, apri https://ntfy.sh/app oppure installa l'app desktop.
2. Iscriviti al topic scritto in `config.json` (`ntfy_topic`). **Cambialo con una stringa tua e lunga**: chiunque la conosca può leggere le notifiche.

## 2. Funzionamento automatico (consigliato, gratis)
1. Crea un repository su GitHub (con account gratuito deve essere pubblico per usare Pages) e carica questa cartella.
   Poi Settings -> Secrets and variables -> Actions -> New secret: nome `NTFY_TOPIC`, valore il tuo topic segreto (così non resta visibile nel repo).
2. Settings -> Pages -> sorgente: branch `main`, cartella `/docs`.
3. Actions -> "Scansione Nasdaq" -> Run workflow per il primo avvio.
   Poi gira da solo ogni sera dopo la chiusura di Wall Street.
4. Apri l'indirizzo di Pages dal telefono -> menu del browser -> "Installa app".
   Su Windows: Edge/Chrome -> "Installa".

## 3. Funzionamento solo in locale su Windows
Installa Python 3.9+ e fai doppio clic su `avvia_windows.bat`.
Per l'esecuzione automatica usa Utilità di pianificazione alle 22:30 (lun-ven).
Le notifiche arrivano comunque anche sul telefono tramite ntfy.

## Come leggere un alert
Ogni alert di acquisto indica una **fascia di apertura** ("compra domani SOLO se apre tra X e Y $").
È la conferma del giorno dopo: se il titolo apre fuori fascia il segnale viene annullato
(la dashboard lo mostra in "Annullati all'apertura") e arriva una notifica `ANNULLATO`.
Dopo l'acquisto imposta su eToro stop e obiettivo usando le distanze indicate nell'alert (sono in dollari rispetto al tuo prezzo di acquisto reale).

## Strategia BREAKOUT
Rimane la rottura del massimo a 20 giorni in un trend rialzista, ma con filtri contro i falsi breakout:

- **Trend**: QQQ sopra la media a 200 giorni (o al massimo 2% sotto, `market_tolerance_pct`); titolo con prezzo > SMA50 > SMA200 e SMA50 in salita o piatta (tolleranza -0,2% in 10 giorni).
- **Rottura vera**: la *chiusura* deve stare oltre il massimo dei 20 giorni precedenti (di almeno 0,05 ATR), ma non oltre 1,8 ATR sopra: niente inseguimento.
- **Chiusura forte**: candela rialzista che chiude nel 35% alto del suo range (le lunghe ombre superiori sono il segno tipico del rifiuto).
- **Volumi** almeno 1,3 volte la media a 20 giorni.
- **RSI** tra 48 e 72 (RSI di Wilder, come su eToro/TradingView).
- **Niente candele climax** (range oltre 2,8 ATR) né gap da notizie oltre 1,5 ATR.
- **Base ordinata**: i 20 giorni precedenti non devono essere troppo ampi (max 8 ATR).
- **Poca resistenza sopra**: prezzo entro il 12% dal massimo annuale.
- **Forza relativa**: il titolo non deve fare peggio di QQQ di oltre 2 punti negli ultimi 60 giorni.
- **Conferma all'apertura**: se il giorno dopo apre sotto il livello rotto (-0,1 ATR) è un falso breakout e il segnale cade; se apre oltre +1 ATR dalla chiusura non lo si insegue.
- **Uscita anticipata sul falso breakout**: nei primi 3 giorni di borsa, se una candela chiude sotto il livello rotto di oltre 0,3 ATR il breakout è fallito. Ricevi la notifica `ESCI DOMANI` la sera stessa e l'uscita viene registrata all'apertura del giorno dopo, senza aspettare lo stop. Si regola con `fail_exit_days` e `fail_exit_tol_atr` in `config.json` (`fail_exit_days: 0` la disattiva).
- Obiettivo +4 ATR, stop -2 ATR, chiusura massima dopo 20 giorni di borsa.

## Strategia RIMBALZO
Cerca un ipervenduto che sta tornando a salire, dentro un trend di fondo rialzista.

Condizioni obbligatorie:
- QQQ sopra la media a 200 giorni (o al massimo 2% sotto) e titolo sopra la propria SMA200.
- **RSI(14)** sceso a 42 o meno nelle ultime 5 sedute, oggi in risalita e non oltre 58.
- **MACD(12,26,9)**: la linea MACD incrocia **dal basso verso l'alto** la linea segnale (negli ultimi 3 giorni; con `macd_cross_days: 1` solo oggi).
- Prezzo almeno 0,2 ATR sotto la media a 20 giorni (spazio per risalire) e calo dal massimo a 20 giorni non oltre il 25% (evita i "coltelli che cadono").

Conferme aggiuntive (ne servono almeno 2 su 5):
1. **Bande di Bollinger (20, 2)**: nelle ultime 5 sedute il minimo ha toccato la banda inferiore o ne è stato vicino (entro il 15% della larghezza delle bande), e oggi ha smesso di scendere e sta risalendo (chiude sopra la chiusura di ieri, senza fare un nuovo minimo).
2. **Stocastico (14,3,3)**: incrocio rialzista %K su %D partendo da ipervenduto (<= 38).
3. **Candela di rimbalzo**: chiude verde e nella parte alta del range.
4. **Volumi** almeno al 90% della media.
5. **MACD che incrocia sotto lo zero** (pullback profondo, non un semplice rallentamento).

Gestione: obiettivo +2 ATR, stop -1,5 ATR, chiusura massima dopo 5 giorni di borsa.
Conferma all'apertura: se apre oltre 0,5 ATR sotto la chiusura il rimbalzo è fallito; oltre +1 ATR è già avvenuto. In entrambi i casi il segnale cade.

## Configurazione
`config.json` ha una sezione per strategia (`breakout`, `rimbalzo`) e i parametri comuni (importo, tasse, cambio).
Ogni valore non scritto usa il default in `scanner.py`. Si può disattivare una strategia con `"enabled": false`.
Se una sera non arriva nessun segnale, il log (Actions -> Scansione Nasdaq) indica quali filtri hanno escluso più titoli,
così sai quale soglia allentare.

## Statistiche e controlli sui dati
- **Statistiche** (`tradestats.py`): per ogni strategia la dashboard mostra vittorie con intervallo di confidenza al 95%,
  netto medio per operazione, profit factor, drawdown massimo e la percentuale di vittorie necessaria per il pareggio dopo costi e tasse.
  Il **verdetto** dice se il risultato è distinguibile dal caso: con meno di 30 operazioni chiuse è sempre "campione troppo piccolo".
- **Qualità dei dati**: prima di analizzare, lo scanner scarta i titoli con dati non aggiornati, prezzi incoerenti, volumi nulli
  o salti anomali (>35% in un giorno, tipici di split mal gestiti). Il motivo compare nel log e nella dashboard.

## Backtest (taratura sullo storico)
`backtest.py` rifà girare le due strategie su 3 anni di storico Yahoo con le stesse funzioni dello scanner
(conferma all'apertura, stop, obiettivo, scadenza, costi e tasse) e le confronta con ingressi casuali.

    python backtest.py                              # breakout e rimbalzo con config.json
    python backtest.py --strategy rimbalzo --grid   # prova varianti del rimbalzo (anche obiettivo a 2,5 e 3 ATR)
    python backtest.py --strategy breakout --grid   # varianti del breakout (anche senza uscita anticipata)

Fidati dei numeri solo con almeno ~30 operazioni, e solo se la variante va bene sia nella "1a parte"
sia nella "2a parte" del periodo e batte la "base". Lo storico viene salvato in `backtest_cache.json`
(non caricarlo su GitHub; usa `--refresh` per riscaricarlo).

## Note fiscali
Conversione EUR/USD: 0,5% per lato (da verificare sul tuo conto). Con eToro sei in regime dichiarativo:
il 26% va indicato nella dichiarazione dei redditi; le minusvalenze sono compensabili per 4 anni.
Il calcolo è una stima e non sostituisce un commercialista.
Nel rimbalzo (posizioni brevi) cambio e commissioni pesano di più sul rendimento: per questo c'è un profitto netto minimo (`min_net_profit_eur`).

Strumento statistico, non consulenza finanziaria. Nessun profitto è garantito.
I filtri sono regole classiche dell'analisi tecnica, non ottimizzate su dati storici.

### Novità di questa versione
- **Criteri di attivazione leggermente ammorbiditi** (valori in `config.json`; i precedenti sono indicati tra parentesi):
  breakout volumi 1,3 (1,4), RSI 48-72 (50-70), chiusura nel 35% alto (30%), margine di rottura 0,05 ATR (0,1),
  estensione max 1,8 ATR (1,5), climax 2,8 ATR (2,5), base 8 ATR (7), entro il 12% dal massimo annuale (10%),
  forza relativa con 2 punti di tolleranza; rimbalzo RSI <= 42 (40) e max 58 (55), MACD entro 3 giorni (2),
  spazio 0,2 ATR (0,25), stocastico <= 38 (35), Bollinger 15% (10%), candela di rimbalzo 0,55 (0,6), volumi 0,9x (1,0x);
  profitto netto minimo 12 € (15 €); tolleranza sul mercato: QQQ fino al 2% sotto la SMA200.
  Per tornare ai valori precedenti basta reimpostarli in `config.json`.
- **Download in parallelo** (6 connessioni) con nuovi tentativi automatici: scansione più veloce e meno titoli
  scartati per "download non riuscito".
- RSI e ATR calcolati **una sola volta** per titolo e condivisi tra le due strategie.
- `data.json` contiene ora anche `funnel` (filtri che hanno escluso più titoli) e la distanza di QQQ dalla SMA200:
  la dashboard li mostra, così vedi subito perché non ci sono segnali.
- **Nuova dashboard** in stile Apple: tema chiaro/scuro (pulsante luna), riepilogo in evidenza, grafico ad area,
  schede per le operazioni aperte. Tutti i dati della versione precedente sono ancora presenti.

### Verifica con backtest su ogni segnale
Ogni sera, prima di cercare i nuovi segnali, lo scanner scarica 2 anni di storico e rifà girare **le due strategie
giorno per giorno** su tutti i titoli (senza guardare il futuro), simulando ogni operazione con le stesse regole
dal vivo: conferma all'apertura, stop, obiettivo, scadenza, uscita sul falso breakout, costi e tasse.

Ogni nuovo segnale riceve un'etichetta aggiuntiva, **senza bloccare la notifica**:
- **Confermato dal backtest**: la strategia ha almeno 30 operazioni simulate, netto medio > 0 e profit factor >= 1;
  inoltre, se il titolo ha almeno 3 precedenti, anche su quel titolo il netto medio è positivo.
- **Non confermato dal backtest**: manca almeno una di queste condizioni (il motivo è scritto nella notifica).

La notifica è quella di sempre, con in più `- backtest: confermato/non confermato` nel titolo e una riga
`BACKTEST: ...` all'inizio del testo. La dashboard mostra l'etichetta su segnali, operazioni aperte e storico,
una sezione **Backtest** con i risultati simulati per strategia e il confronto dei **risultati reali** tra segnali
confermati e non confermati (per capire, nel tempo, se il verdetto aiuta davvero).

Soglie nella sezione `backtest` di `config.json` (`"enabled": false` per disattivarlo). Il backtest allunga la
scansione serale di circa 1-3 minuti. Limiti: 2 anni sono un solo regime di mercato; il backtest non considera
il limite di 3 segnali al giorno né lo slittamento dei prezzi.
