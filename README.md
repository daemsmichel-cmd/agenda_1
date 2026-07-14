# Agenda dubbele boekingen

Een kleine lokale webapp voor dubbele boekingen:

- contacten beheren;
- project, locatie, datum, tijd en beschrijving vastleggen;
- een mail naar het geselecteerde contact sturen;
- hetzelfde bericht via WhatsApp klaarzetten;
- per boeking een prioriteitenlijst met reservecontacten bijhouden;
- antwoordlinks `ja` en `nee` verwerken;
- de datum groen, rood of geel tonen op basis van de reactie.

## Starten

```bash
python3 app.py
```

Open daarna:

```text
http://127.0.0.1:5001
```

De data wordt opgeslagen in `data/agenda.sqlite3`.

## Publiceren via GitHub en Railway

Het project bevat een `railway.json`, Python-versiekeuze, healthcheck en een
GitHub Actions-controle. Om te publiceren:

1. Maak een nieuwe GitHub-repository en push deze projectmap. Het lokale
   `data/agenda.sqlite3`-bestand wordt bewust niet naar GitHub gestuurd.
2. Kies in Railway `New Project` → `Deploy from GitHub repo` en selecteer de
   repository.
3. De app start standaard met gebruiker `Michel` en paswoord `admin`. Je kunt die
   waarden desgewenst met Railway-variabelen overschrijven:

   ```text
   APP_USER=Michel
   APP_PASSWORD=<een ander wachtwoord>
   SESSION_SECRET=<een lange willekeurige waarde>
   COOKIE_SECURE=1
   ```

   Een sessiegeheim kun je lokaal maken met:

   ```bash
   python3 -c "import secrets; print(secrets.token_urlsafe(48))"
   ```

4. Voeg in Railway een Volume toe met mountpad `/data`. De app gebruikt
   automatisch `RAILWAY_VOLUME_MOUNT_PATH`, zodat contacten, boekingen en de
   Google Agenda-koppeling deploys overleven.
5. Genereer bij Networking een publiek Railway-domein. De app gebruikt
   standaard `https://agenda1-production-3f32.up.railway.app` voor de ja/nee-links
   in e-mail en WhatsApp. Met `APP_BASE_URL` kun je dit later overschrijven.

### Als Railpack geen applicatie vindt

Controleer bij de Railway-service onder `Settings` → `Source` of de juiste
GitHub-repository en branch zijn geselecteerd. Laat `Root Directory` leeg wanneer
de bestanden `app.py`, `requirements.txt` en `railway.json` in de hoofdmap van de
repository staan. Verwijder ook een eventueel oud Custom Start Command; de
meegeleverde `railway.json` start de app via `sh start.sh`.

Een buildlog waarin bij `The app contents that Railpack analyzed contains` alleen
`./` staat, betekent dat Railway een lege of verkeerde bronmap bouwt. Dat kan niet
door de Python-code worden opgelost: koppel dan de repository opnieuw of corrigeer
de ingestelde `Root Directory`.

Gebruik met SQLite en één Volume slechts één Railway-replica. Zonder Volume is
de database tijdelijk en kan data bij een nieuwe deploy verdwijnen. Railway
controleert de app via de publieke route `/health`.

## Login

De app vraagt eerst om login. Ook op Railway zijn dit standaard:

```text
naam: Michel
paswoord: admin
```

Je kunt dit lokaal of op Railway overschrijven met omgevingsvariabelen:

```bash
export APP_USER="Michel"
export APP_PASSWORD="een-sterker-wachtwoord"
export SESSION_SECRET="lange-willekeurige-tekst"
python3 app.py
```

## Mail versturen

Zonder SMTP-configuratie opent de app een kant-en-klare mail via je mailprogramma.

Voor echte verzending zet je deze omgevingsvariabelen:

```bash
export SMTP_HOST="smtp.example.com"
export SMTP_PORT="587"
export SMTP_USER="jij@example.com"
export SMTP_PASSWORD="app-password"
export SMTP_FROM="jij@example.com"
export APP_BASE_URL="http://127.0.0.1:5001"
python3 app.py
```

Gebruik voor echte externe ontvangers een `APP_BASE_URL` die zij kunnen bereiken.

## WhatsApp en prioriteiten

Vul bij contacten een telefoonnummer in. De knop `WhatsApp` opent WhatsApp met een
vooraf ingevuld beschikbaarheidsbericht en dezelfde ja/nee-links als de mail.
Belgische nummers zonder landcode krijgen standaard `32`. Voor een ander land:

```bash
export WHATSAPP_COUNTRY_CODE="31"
```

Bij een nieuwe boeking kun je reservecontacten selecteren. De selectievolgorde is
de prioriteitsvolgorde. Nadat het actieve contact `Nee` antwoordt, wordt de volgende
persoon gemarkeerd en kun je die met `Volgende aanduiden` actief maken.

## Contacten importeren

Gebruik `CSV importeren` bij Contacten. Het bestand mag komma's of puntkomma's
gebruiken en heeft deze kolommen:

```text
Naam;Email;Telefoon nummer
Jan Janssens;jan@example.com;+32470123456
```

Bestaande contacten met hetzelfde e-mailadres of telefoonnummer worden bijgewerkt.
Met `CSV exporteren` download je dezelfde drie kolommen. Via `Bewerken` kun je een
contact rechtstreeks in het adresboek aanpassen.

## Google Agenda tonen

De app kan een Google Agenda alleen-lezen in de kalender tonen. Open in Google
Agenda op een computer: `Instellingen` → kies de agenda → `Agenda integreren` en
kopieer het `Geheime adres in iCal-indeling` (of het publieke iCal-adres van een
publieke agenda). Plak de HTTPS-link die eindigt op `.ics` in het koppelingsvak.

De geheime link wordt lokaal in SQLite bewaard, wordt niet opgenomen in back-ups
en mag niet met anderen worden gedeeld. Synchroniseren gebeurt handmatig met
`Nu synchroniseren`.

In het overzicht onderaan staat per datum ook een knop `Bevestig`. Die stuurt een projectbevestiging naar de contactpersoon.

## Export en import

Gebruik de knoppen `Back-up maken` en `Back-up laden` bovenaan in de app.

- `Export` downloadt een JSON-bestand met alle contacten en boekingen.
- `Import` leest zo'n JSON-bestand opnieuw in en vervangt de huidige lokale database.
