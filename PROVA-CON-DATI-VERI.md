# Provare la dashboard con dati veri

Procedura verificata sulla documentazione Microsoft il 31/12/2026.

## 1. Avere un'organizzazione

**Se ne hai già una** (lavoro, scuola, un collega che ti invita) passa al punto 3. Per quella
di un'azienda controlla prima che le regole interne permettano di creare un token.

**Se devi crearla:**

1. Serve un abbonamento Azure attivo: Microsoft lo richiede per ogni nuova organizzazione.
   Se non ce l'hai, crea un account gratuito da https://azure.microsoft.com/free.
2. Vai su https://dev.azure.com, accedi e scegli **New organization**.
3. Scegli nome, area geografica e abbonamento.

I primi 5 utenti con Boards e Repos sono gratuiti. Non attivare servizi a pagamento.

## 2. Creare qualche dato di prova

1. **New project**: nome a piacere, version control **Git**, work item process **Agile**.
2. **Project settings > Project configuration > Iterations**: dai a uno sprint due settimane
   di date che comprendano oggi (**Set dates**).
3. **Boards > Work items**: crea Epic, Feature, User Story, Task e Bug. Assegnali a te, collega
   ognuno al padre (**Add link > Existing item > Parent**) e metti Task e Bug nello sprint.
4. Porta una Task su *Active* e metti una scadenza a un'altra, se il campo è presente.
5. **Repos > Files > Initialize**: crea il primo file del repo.
6. Apri una Task, sezione **Development > Create a branch**. Modifica un file nel nuovo branch
   e apri la pull request: resta collegata alla Task.
7. Ripeti e completa una delle PR, così compare anche tra quelle concluse.

Per vedere una review che aspetta te serve un secondo utente che apra una PR e ti aggiunga
come revisore.

## 3. Creare il token

1. In `https://dev.azure.com/<organizzazione>` apri **User settings > Personal access tokens**.
2. **New Token**: scegli la singola organizzazione e una scadenza breve.
3. Tra i permessi scegli solo **Work Items: Read**, **Code: Read** e **Project and Team: Read**.
4. Copia il token: non viene mostrato di nuovo.

## 4. Collegare la dashboard

1. Copia `.env.example` in `.env`.
2. Scrivi in `ADO_ORG` solo il nome dell'organizzazione, non l'indirizzo completo, e in
   `ADO_PAT` il token.
3. Esegui `docker compose up -d` e ricarica http://localhost:8080.

La scritta "Dati di esempio" deve sparire. Non incollare il token in chat, email o commit.
Per tornare alla demo svuota le due righe ed esegui di nuovo il comando.

## 5. Cosa controllare

- Ci sono tutte le attività assegnate a te, e nessuna conclusa.
- Il percorso arriva fino all'Epic.
- Ogni PR sta sotto la sua Task, con lo stato giusto.
- "Sprint corrente" mostra lo sprint con le date di oggi.
- Non compaiono avvisi in cima alla pagina.
