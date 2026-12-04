# 🎱 Snooker Live Alert — strategie sperimentali S1/S2

Bot GitHub Actions pubblico, feed MoviOdds, un messaggio Telegram per match idoneo e per destinazione. Nessuna scommessa automatica. Codice pubblico ma chiavi e stato riservati.

## Strategie

- **S1**: favorita pre-match quota **1,30–1,80** perde il primo frame ed è sotto **0–1**. Positivo se il punteggio passa a **1–1**; negativo se la sfavorita arriva a **0–2**. Se il bot osserva direttamente **1–2**, l'esito è **non verificabile**.
- **S2**: sulla stessa situazione, la favorita **vince il match**. La conferma richiede una voce `status=finished` coerente da `/results?sport=snooker`. Uno stato `unknown` non viene conteggiato come sconfitta.
- La favorita è individuata soltanto con **due quote pre-match del mercato vincente partita** non sospese, con quote e punteggi non obsoleti. Nessun alert dedotto se il primo punteggio osservato è già 0–2.
- I report contano le consegne Telegram confermate, separano S1/S2 e formato del match (quando il feed lo fornisce); il tasso è ✅/(✅ + ❌).

## Configurazione obbligatoria

In **Settings → Secrets and variables → Actions → Secrets**:

| Secret | Valore |
|---|---|
| `MOVIODDS_API_KEY` | La chiave MoviOdds già utilizzata dagli altri bot |
| `TELEGRAM_BOT_TOKEN` | Token del bot Telegram, autorizzato nel nuovo canale |
| `TELEGRAM_CHANNEL_ID` | ID numerico canale, tipicamente `-100...` |
| `SNOOKER_STATE_KEY` | Nuova chiave Fernet distinta per questo repo |
| `TELEGRAM_PRIVATE_CHAT_ID` | Facoltativo. ID numerico positivo della chat privata con il bot |

Con `TELEGRAM_PRIVATE_CHAT_ID` gli alert e le spunte arrivano anche in chat privata. La chat dev'essere già avviata con il bot. I report vengono pubblicati nel canale.

Genera la chiave Fernet in locale con `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`; non pubblicarla. Lo storico sarà cifrato in `snooker_state.enc`.

Poi in **Variables**, imposta **`SNOOKER_ENABLED=true`**. Fino a quel momento il monitor non esegue chiamate o alert. Gli altri bot non vengono toccati.

## Frequenza e limiti

Cron-job.org avvia il monitor live ogni **20 minuti**, tra le **08:00 e le 23:59 Europe/Rome**, tramite `workflow_dispatch` sul branch `main`. Limiti: **48 chiamate quote** e **4 chiamate risultati** al giorno UTC. Questi limiti di sicurezza non sostituiscono il budget condiviso del piano MoviOdds: controllarlo prima di abilitare. Il campionamento può **perdere un transitorio 0–1**; non si tratta di un flusso frame-by-frame continuo. L’orario di esecuzione dipende anche dalla coda di GitHub Actions.

### Prova ibrida

1. Aggiungi la chiave di [SnookerAPI.net](https://snookerapi.net/) come secret `SNOOKERAPI_API_KEY`.
2. Esegui il workflow con **preview_snookerapi** selezionato. Il test esegue una sola chiamata SnookerAPI, senza accessi a MoviOdds, invii Telegram o modifiche allo stato.
3. Dopo la verifica, imposta la variabile **`SNOOKER_SOURCE=hybrid`**. La modalità predefinita è `moviodds`.

In modalità ibrida, il monitor legge il tabellone SnookerAPI ogni 20 minuti (fino a 48 chiamate al giorno UTC). MoviOdds serve solo per le quote pre-match, fino a due chiamate al giorno UTC. Le finestre predefinite sono le 13:40 e le 19:40 italiane per le sessioni delle 14:00 e delle 20:00. Per altri programmi usa, ad esempio, `SNOOKER_PREMATCH_SLOTS=12:40,18:40`. La chiamata parte solo se SnookerAPI mostra almeno una partita programmata quel giorno. L'abbinamento richiede entrambe le identità e la data, senza duplicati. L'esito arriva dallo stesso tabellone live, senza chiamate ai risultati MoviOdds.

Il test rispetta la frequenza e il budget del workflow, ma un risultato incompleto o una partita non abbinabile non genera alert. Se lo 0–1 passa fra due scansioni, resta possibile perdere il segnale.

Report del giorno precedente alle **08:15**, report del mese precedente il primo del mese alle **09:00** (Europe/Rome); opzione manuale **preview**. Un invio Telegram ambiguo viene riservato per prevenire duplicati, ma può richiedere verifica manuale.

## Test e avvio

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

Dopo aver configurato chiavi, canale e variabile, esegui manualmente il workflow **Snooker S1 S2 Live** per verificare il feed reale. È normale che un giro riuscito non invii notifiche se non ci sono segnali.

**Limite noto**: per snooker MoviOdds documenta che bet365 può togliere il match prima che il frame decisivo compaia. I risultati `unknown` non sono conteggiati come vittorie o sconfitte. Non sono ancora state confermate su un match reale le quote vincente, il punteggio live e l'invio Telegram.
