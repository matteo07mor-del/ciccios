# Segnali Nasdaq · Quattro screener (orizzonte 1-5 sedute)

## Navigazione
- **Top List**: prime 5 posizioni per ognuno dei 4 screener.
- **Screener singoli**: tutti i titoli, filtri "qualificati" / "vicini ai requisiti" (manca 1 solo filtro), ricerca, CSV, dettaglio di indicatori, filtri e notizie.
- **News**: giornale delle notizie con cache nel browser (vedi sotto).

## Screener e soglie
| Screener | Filtri (tutti obbligatori per "Qualificato") |
|---|---|
| **Breakout** | prezzo > 10 $ · volume medio 20g > 1M · volume relativo > 1,5 · RSI 50-65 · prezzo > SMA20 e SMA50 · settimana tra 0% e +8% · entro 3% dal massimo delle 20 sedute precedenti (o gia' sopra) · ATR 2-6% |
| **Momentum** | volume medio > 1M · volume relativo > 1,5 · RSI 55-70 · giorno +1/+5% · settimana +3/+10% · prezzo > SMA20 e SMA50 · MACD sopra la linea segnale · ATR > 2% |
| **Reversal** | volume medio > 1M · settimana < -5% · RSI 25-40 · volume relativo > 1,2 · prezzo sotto SMA20 o appena tornato sopra · istogramma MACD in miglioramento · ATR 2-6% |
| **News Catalyst** | notizia catalizzatrice (trimestrale, guidance, analisti, prodotti, contratti, approvazioni, acquisizioni, rischi legali...) nelle ultime 72 ore · volume relativo > 1 · reazione del prezzo coerente (notizia positiva e titolo non in calo, o negativa e titolo non in rialzo) · volume medio > 1M |

Notizie per il News Catalyst: feed Yahoo Finance di ogni titolo dell'universo, scaricato a ogni scansione, piu' l'archivio `docs/news.json`.

**Non verificato automaticamente**: la capitalizzazione (> 2 mld $ / > 5 mld $ per il Reversal), perche' la fonte dati gratuita non la fornisce. L'universo (Nasdaq-100 + grandi titoli NYSE/Nasdaq) e' composto da large cap, ma controllala su eToro prima di operare.

## eToro
- **`etoro_disponibili.txt`**: i 267 titoli dell'universo con il ticker eToro (es. BRK-B -> BRK.B). Ogni riga indica la fonte: pagina eToro verificata, oppure appartenenza a S&P 500 / Nasdaq-100 (eToro li offre tutti, annuncio del 17/11/2025). Per escludere un titolo cancella la riga o commentala con `#`.
- Nella dashboard ogni titolo ha il link **eToro ↗** alla sua pagina; i titoli non in elenco mostrano **eToro?**.
- **Costi (solo informativi, nessun filtro)**: nel dettaglio del titolo trovi obiettivo (+2 ATR), stop (-1,5 ATR), costi eToro stimati e netto dopo tasse all'obiettivo e allo stop. Parametri in `config.json` (importo, cambio, commissioni, IVAFE, tasse 26%).

## Backtest (`backtest_screeners.py`)
Workflow **Backtest screener**: ogni sabato e su richiesta (Run workflow, periodo 3y o 5y). Usa le stesse regole di `screeners.py`: ingresso all'apertura successiva al segnale, obiettivo +2 ATR, stop -1,5 ATR, uscita entro 5 sedute, costi eToro e tasse inclusi. Confronta anche Momentum con e senza "MACD sopra zero". News Catalyst non e' testabile (manca lo storico delle notizie). Risultati in `docs/backtest.json` e nella pagina Screener singoli.

## Scansione ogni 30 minuti + live
- **GitHub** (`scan.yml`): scansione completa di tutti i titoli ogni 30 minuti, lun-ven dalle 13:00 alle 21:30 UTC (14:00-22:30 in Italia con l'ora solare, 15:00-23:30 con quella legale). L'ultima, a mercato chiuso, e' quella definitiva.
- **Live nella dashboard** (`docs/live.js`): con la pagina aperta, durante la seduta, ogni 2 minuti aggiorna i titoli candidati (prime 5 di ogni lista, qualificati e a un filtro dai requisiti, massimo 45) con la quotazione Yahoo e ricalcola tutti i filtri con le stesse formule di `screeners.py`. Le classifiche si riordinano da sole; i titoli aggiornati mostrano **live** con l'orario.
- La dashboard ricontrolla `data.json` ogni 10 minuti e, se c'e' una scansione nuova, la carica senza ricaricare la pagina.
- Seduta in corso: il volume relativo e' **proiettato** sull'intera giornata con una curva media dei volumi (stima) e l'ATR usa solo candele complete. Nei primi 30 minuti di seduta si usano i dati della seduta precedente e il live resta fermo.
- Limiti: quotazioni gratuite tramite proxy pubblici (possibile ritardo di qualche minuto, a volte non raggiungibili: in quel caso restano i dati della scansione). I titoli fuori dai candidati si aggiornano solo con la scansione. Obiettivo, stop e costi restano calcolati al prezzo dell'ultima scansione.
- Le notizie per titolo (News Catalyst) si riscaricano al massimo ogni ~2 ore; nelle scansioni intermedie si riusano quelle gia' scaricate, per non sovraccaricare Yahoo.
- Ogni scansione salva `data.json` (circa 18 aggiornamenti al giorno): il repository cresce piu' in fretta, ma resta nei limiti di GitHub.

## News: cache e solo notizie nuove
- Primo avvio: l'app scarica l'archivio completo (`news.json`, 7 giorni) e lo salva nel browser.
- Aperture successive della scheda News: le notizie compaiono **subito dalla cache**, senza download.
- Se l'ultimo aggiornamento ha piu' di 10 minuti: scarica solo `news-latest.json` (ultime 6 ore) e, dalle fonti live, solo le ultime 24 ore. Le notizie gia' presenti non vengono rielaborate.
- Cache: massimo 1.500 notizie, piu' vecchie di 7 giorni eliminate automaticamente.
- Sul server `news_fetch.py` e' incrementale: parte dall'archivio esistente e cerca solo le ultime 24 ore (ricerca a 7 giorni solo se l'archivio manca o ha piu' di un giorno).
- "Aggiorna news" forza il controllo delle notizie nuove.
- Se non arrivano notizie nuove il workflow non riscrive i file: nessun commit inutile sul repository.

## Avvio
Carica la cartella nel repository mantenendo `docs/` e `.github/workflows/`. Esegui una volta **Scansione Nasdaq**, **Archivio news** e **Backtest screener** da GitHub Actions (Run workflow). Al primo avvio controlla nel log della scansione quanti titoli risultano validi: se molti sono scartati con "download non riuscito", Yahoo sta limitando le richieste.

## Compatibilita' e storico
`scanner.py` resta come libreria di indicatori (non viene piu' eseguito come scanner). `backtest.py` e lo storico delle operazioni precedenti sono conservati.

**Nota**: le soglie sono configurazioni iniziali di ricerca, non parametri validati con backtest. Lo score ordina i risultati, non e' una probabilita' di guadagno. Non e' consulenza finanziaria.
