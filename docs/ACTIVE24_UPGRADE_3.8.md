# Aktualizace ACTIVE24 forku z 2.245 na 3.8

## Připravený kód

Větev `upgrade/active24-v3.8` slučuje původní fork na commitu
`4d72550325d26ea7d22246ca2334f6db1b2acf35` s upstream tagem `v3.8`
(`42fc09d2180ea469f58fe53efa81df308bc98524`). `main` zůstává na 2.245.

Zachovány jsou ACTIVE24 DNS-01, mazání pouze konkrétní TXT hodnoty, interní
ACME suffixy typu `homeland`, jejich EAB omezení, sestavování frontendu ze
stejné revize jako backend a vlastní GHCR workflow. Provider nyní používá
rozhraní `delete_txt_record(..., record_value)` z 3.8. Nová upstream ochrana
souběžných objednávek zůstává zachovaná. Není potřeba vlastní migrace schématu.
Podrobnosti: [implementace](ACTIVE24_IMPLEMENTATION.md).

## Ověření a sestavení

```bash
python3 -m venv /tmp/ucm-38-test
/tmp/ucm-38-test/bin/pip install -r backend/requirements.txt pytest==9.2.0 pytest-xdist==3.8.0
PYTHON=/tmp/ucm-38-test/bin/python scripts/ci/test-active24.sh -n 4 --dist loadfile
npm --prefix frontend ci
npm --prefix frontend run build

docker build \
  --build-arg VCS_REF="$(git rev-parse HEAD)" \
  --build-arg VERSION=3.8-active24 \
  --build-arg BUILD_DATE="$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  --build-arg UCM_APT_REFRESH="$(date -u +%Y%m%d)" \
  --build-arg OCI_SOURCE=https://github.com/norman67cz/ultimate-ca-manager \
  -t ucm-active24:3.8 .
```

Sestavujte z commitnuté větve, aby OCI revision odpovídala skutečnému obsahu.
CI běží i pro PR do `main` a pro větve `upgrade/active24-*` a
`release/active24-*`. Publikuje pouze při pushi tagu `active24-v*` nebo při
ručním spuštění s `publish=true`. Návrh prvního tagu je `active24-v3.8.1`;
samotná příprava větve tento tag ani image nepublikuje. Interní verze aplikace
v `VERSION` zůstává `3.8`.

## Povinná cesta databáze

**2.245 → 2.254 / 2.254.x → 3.8.** Přímý start 3.8 nad databází 2.245 je odmítnut.
Meziverze musí skutečně dokončit migrace databáze; nestačí změnit VERSION ani
ručně označit migrace za provedené. Mezi 2.254 a 3.8 není potřeba postupně
instalovat každou verzi 3.x. Viz [upstream UPGRADE.md](../UPGRADE.md#upgrading-to-v30).

Nejdříve proveďte zkoušku na izolované kopii aktuálních dat. Testy v repozitáři
ověřují syntetickou databázi, nikoliv obsah vaší produkční instalace.

1. Zjistěte způsob nasazení, skutečné datové/config volume nebo adresáře,
   používanou databázi, image digest a všechny externí cesty. Naplánujte odstávku
   ACME klientů, proxy, obnov a dalších zapisujících služeb; v HA zastavte všechny
   uzly. Nedělejte tento přechod jako rolling update 2.x/3.x.
2. Udělejte ověřenou zálohu dat i konfigurace. SQLite kopírujte po zastavení
   všech zapisujících procesů, včetně existujícího `ucm.db-wal`; PostgreSQL
   zálohujte pomocí `pg_dump`. Zálohujte celé `/etc/ucm`, zejména `master.key`,
   případné `secret.key`, `audit-chain.keys` a konfiguraci. Uchovejte také
   původní image/package a nasazovací konfiguraci. Samotný soubor DB nestačí.
3. Zachovejte **stejný `UCM_DB_ENCRYPTION_KEY`** pro uložené integrační údaje
   a **stejný master key / `KEY_ENCRYPTION_KEY`** pro privátní klíče certifikátů.
   Pokud databázový klíč není nastaven, závisí na identitě původního systému;
   před přenosem na jiný host nebo kontejner vyřešte převod klíče podle
   [upstream příručky](../UPGRADE.md). Pouhé vygenerování nového klíče stávající
   údaje ACTIVE24 nerozšifruje. Klíče nevypisujte do CI logů ani neukládejte do Gitu.
4. Dokončete mezikrok 2.254.x. Při použití standardního upstream image neprovozujte
   ACTIVE24 objednávky: tento image neobsahuje váš provider. Pro SQLite lze
   nejprve na kopii použít pouze migrační runner, bez spuštění webu a plánovače:

   ```bash
   # Doplňte existující názvy volume a soubor prostředí; nepoužívejte nové prázdné volume.
   # Soubor prostředí musí obsahovat stejné klíče a správnou cestu k DB.
   docker run --rm --network none \
     --env-file /ABSOLUTNI/CESTA/ucm-upgrade.env \
     -v EXISTUJICI_DATA_VOLUME:/opt/ucm/data \
     -v EXISTUJICI_CONFIG_VOLUME:/etc/ucm \
     -w /opt/ucm/backend \
     --entrypoint /opt/ucm/venv/bin/python \
     neyslim/ultimate-ca-manager:2.254.9 migration_runner.py run
   ```

   Image musí být stažený předem. Zkontrolujte úspěšný návratový kód a následně
   `migration_runner.py status`, že nezbývá žádná migrace. Tento příkaz je šablona
   pro standardní SQLite volume; pro PostgreSQL zachovejte databázové připojení
   a odpovídající síť. Pro DEB/RPM postupujte přes instalaci/spuštění 2.254.x podle
   upstream návodu. Neupravujte registr migrací ručně. Uchovejte další zálohu po
   úspěšném mezikroku, ještě před 3.8.
5. Nahraďte image připraveným **fork image 3.8**, zachovejte volume, klíče,
   porty a ostatní nastavení. U Dockeru při prvním přechodu nastavte
   `UCM_ACCEPT_MAJOR_UPGRADE=3`. Vyčkejte na dokončení migrací a zdravý stav.
   První start potřebuje místo pro automatickou kopii SQLite databáze a čas
   na aktualizaci inventáře certifikátů.
6. Ověřte funkce níže a teprve potom obnovte provoz a automatické obnovy.

## Akceptace před obnovením provozu

- Health endpoint vrací verzi `3.8`; login, 2FA a oprávnění fungují.
- Počty CA, certifikátů a jejich vazby odpovídají inventáři před migrací.
- ACTIVE24 je v seznamu providerů a umí rozšifrovat uložené údaje; Test connection
  uspěje. Na vyhrazené testovací zóně ověřte DNS-01 vystavení a obnovu.
- Souběžné wildcard/apex challenge ponechají cizí TXT hodnoty; po dokončení
  zmizí pouze vlastní tokeny. Neúspěšný zápis nespustí validaci u nadřazené CA.
- Local ACME směruje `pve01.homeland`, `host.lab.homeland` a `*.homeland` na
  správnou CA. Bare `homeland` a `evilhomeland` se nevydají. Zkontrolujte také
  vazbu EAB credential na účet a omezení `allowed_domains`.
- ACME proxy, plánované obnovy, DNS provider a přístup k upstream ACME účtu
  fungují v reálném nasazení.
- Pokud používáte mTLS: 3.8 při odvolání certifikátu odhlašuje jeho relace,
  Required režim vyžaduje platný certifikát měnícího administrátora a
  `auth_method` je `mtls`. Viz [poznámky 3.8](../UPGRADE.md#upgrading-to-v38).

Live ACTIVE24 test je ve výchozí sadě vypnutý. Spouští se jen výslovně s
`-m active24_live` a `ACTIVE24_API_KEY`, `ACTIVE24_API_SECRET`, `ACTIVE24_TEST_ZONE`
nastavenými v prostředí; test vytváří a maže TXT záznam v této zóně.

## Návrat

Po migraci na 3.x nespouštějte 2.245 ani 2.254 nad touto upravenou databází.
Zastavte všechny procesy 3.8, obnovte odpovídající kompletní zálohu dat i klíčů
do oddělených čistých cest/volume a spusťte původní image s původní konfigurací.
SQLite zálohu nepřekrývejte WAL souborem z novější databáze. Pro návrat přímo na
2.245 potřebujete zálohu před mezikrokem 2.254, ne až před 3.8.
Změny provedené po záloze budou při návratu chybět; proto provoz uvolněte až
po dokončení akceptace.

## Výsledky ověření této přípravy

- Cílená backendová sada: **483 prošlých testů** (SQLite, Python 3.12).
- Dodatečná kontrola návratu chyby cleanupu a TXT zámků: **19 prošlých testů**.
- EAB allowed domains, EAB limity a změna DNS provideru v UI: **33 prošlých testů**.
- Frontend build včetně 165 předgenerovaných stránek příručky a kontrola
  konzistence překladových klíčů prošly.
- Standardní Docker image se sestavil; izolovaný start s prázdnou databází
  ověřil verzi 3.8, nepřítomnost safe mode, přihlášení administrátora,
  registraci ACTIVE24 v API a HTML frontendu.
- `pip check`, kontrola syntaxe upravených Python souborů a shell skriptu,
  načtení workflow YAML a kontrola whitespace prošly.

Živá ACTIVE24 zóna, produkční databáze, PostgreSQL, HA a FIPS varianta nebyly
v této přípravě ověřovány. GitHub CI poběží až po odeslání větve; image nebyl
publikován a produkční aplikace nebyla aktualizována.
