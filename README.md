# Dashboard Azure DevOps

Una pagina sola, in locale e in sola lettura, con il tuo lavoro su Azure DevOps:

- **Tocca a te**: PR da correggere o completare, review che aspettano te, attività scadute, in scadenza o ferme.
- **Aspetti altri**: le tue PR in review, con i giorni di attesa.
- **Su cosa stai lavorando**: una riga per ogni Epic, Feature, User Story, Task, Bug o altro
  tipo assegnato a te, le più urgenti in cima. Sotto ogni riga
  ci sono le sue PR; aprendola vedi anche le attività collegate; le altre restano richiuse e la ricerca trova anche quelle.
  Puoi filtrare per uno o più tipi. "Albero" segue il backlog (di solito Epic, Feature, User Story,
  Task o Bug) e mostra in grigio i livelli superiori assegnati ad altri; "Elenco" mette in cima le
  urgenze e scrive il percorso completo sotto ogni attività. "Sprint corrente" mostra solo le attività
  nello sprint che, secondo le date in Azure DevOps, comprende oggi.
- **Le tue PR per repo**: cosa hai aperto e completato in 2 settimane, 1 mese o 3 mesi.

"Copia riepilogo" mette negli appunti un testo pronto per lo sprint.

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

## Da sapere

- "Attiva" dipende dalla categoria dello stato: *Proposed* è "da iniziare", *In Progress* e
  *Resolved* sono "in corso". *Completed* e *Removed* sono nascoste.
- Le review assegnate a un gruppo, e non a te per nome, non compaiono.
- Le PR abbandonate non compaiono.
- I dati restano in memoria per 2 minuti; "Aggiorna" li rilegge subito.
- Le soglie dei segnali (per esempio "PR ferma da 5 giorni") sono in cima a `app/dashboard.py`.

## Test

    docker build --target test -t ado-dashboard-test .
    docker run --rm ado-dashboard-test
