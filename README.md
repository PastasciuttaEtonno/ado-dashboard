# Dashboard Azure DevOps

Una pagina sola, in locale e in sola lettura, con il tuo lavoro su Azure DevOps:

- **Tocca a te**: PR con conflitti, modifiche richieste o controlli falliti, review che aspettano te, attività scadute o ferme.
- **Aspetti altri**: le tue PR in review, con i giorni di attesa.
- **Su cosa stai lavorando**: Epic, Feature, User Story, Task e Bug assegnati a te, con le loro PR.
  Come albero del backlog o come elenco ordinato per urgenza, filtrabile per tipo e per sprint corrente.
- **Le tue PR per repo**: cosa hai aperto e completato in 2 settimane, 1 mese o 3 mesi.

"Copia riepilogo" mette negli appunti un testo pronto per lo sprint. Premi `?` per le scorciatoie da tastiera.

## Avvio

    docker compose up -d --build

Poi apri http://localhost:8080. Senza configurazione vedi dati di esempio.
Se la porta è occupata, aggiungi `PORT=8090` al file `.env`.

## Collegare la tua organizzazione

Non ne hai ancora una? Segui [PROVA-CON-DATI-VERI.md](PROVA-CON-DATI-VERI.md).

1. In Azure DevOps apri *User settings > Personal access tokens* e crea un token per la tua
   organizzazione con soli permessi **Read** su *Work Items*, *Code* e *Project and Team*.
2. Copia `.env.example` in `.env` e compila `ADO_ORG` e `ADO_PAT`.
3. Esegui di nuovo `docker compose up -d`.

Il token resta nel container e non arriva mai al browser. `.env` è escluso da git e dall'immagine.

## Collegare Claude

La dashboard è anche un server MCP in sola lettura: Claude vede le stesse priorità della pagina, mai il token.
Con la dashboard avviata, per Claude Code:

    claude mcp add --transport http --scope user ado-dashboard http://localhost:8080/mcp

Poi, in una nuova sessione, chiedi per esempio "cosa tocca a me oggi?" o "riassumi lo sprint corrente".
Strumenti: `tocca_a_me`, `attivita`, `pull_request`. Per scollegarla: `claude mcp remove ado-dashboard --scope user`.

Titoli, nomi e stati che Claude legge vengono inviati ad Anthropic: con dati aziendali verifica che sia permesso.

## Opzionale: Docker in una VM Linux

Serve solo se non puoi installare Docker sul tuo PC. Clona il repo e avvia la dashboard nella VM:

    git clone https://github.com/PastasciuttaEtonno/ado-dashboard.git
    cd ado-dashboard
    docker compose up -d --build

La porta resta chiusa verso la rete, quindi dal tuo PC apri un tunnel SSH e lascialo attivo:

    ssh -N -L 8080:127.0.0.1:8080 utente@indirizzo-vm

Poi apri http://localhost:8080 sul PC. Anche Claude si collega da lì, con lo stesso indirizzo.
Il file `.env` va creato nella VM: `chmod 600 .env` lo rende leggibile solo a te.
Con WSL di solito il tunnel non serve.

## Da sapere

- "Attiva" dipende dalla categoria dello stato: *Proposed* è "da iniziare", *In Progress* e
  *Resolved* sono "in corso". *Completed* e *Removed* sono nascoste.
- Le review assegnate a un gruppo, e non a te per nome, non compaiono.
- Le PR abbandonate non compaiono.
- La pagina rilegge i dati ogni 5 minuti mentre è visibile e quando ci torni; "Aggiorna" lo fa subito.
  Non c'è un database: tra una lettura e l'altra restano in memoria per 2 minuti.
- Le soglie dei segnali (per esempio "PR ferma da 5 giorni") sono in cima a `app/dashboard.py`.

## Test

    docker build --target test -t ado-dashboard-test .
    docker run --rm ado-dashboard-test

## Sicurezza delle dipendenze

    docker build --pull --target check -t ado-dashboard-check .
    docker run --rm ado-dashboard-check

Cerca con Trivy le vulnerabilità note nell'immagine: sistema e librerie Python. Le elenca tutte e fallisce solo
per quelle gravi già correggibili. Su GitHub gira a ogni push e ogni lunedì; Dependabot propone gli aggiornamenti.

Le librerie dirette sono in `requirements.in`; `requirements.txt` blocca anche le indirette, con gli hash.
Per prendere le ultime correzioni di sistema: `docker compose build --pull --no-cache`, poi `docker compose up -d`.
