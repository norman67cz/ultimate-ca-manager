# ACTIVE24 fork: publikace image a upgrade 2.245 → 2.254.9 → 3.8

Pro opravu WebAuthn v plánovaném vydání **active24-v3.8.3** viz
[analýzu, testy, postup nasazení a rollbacku](ACTIVE24_WEBAUTHN_3.8.3.md).

Návod pro fork `norman67cz/ultimate-ca-manager`, službu Docker Compose `ucm`
a původní produkční image
`ghcr.io/norman67cz/ultimate-ca-manager-active24:active24-v2.245.1`.

Stav přípravy k 12. 12. 2026: PR #1 je sloučený do `main`, kód aplikace má
verzi `3.8`. Ověřený merge commit je
`4613abf68982e33c8e652998360bc8aa7c58f15a`.
První publikační tag **`active24-v3.8.1`** již existuje na uvedeném commitu.
Pro nové vydání s diagnostikou ACTIVE24 použijte **`active24-v3.8.2`** podle
[postupu níže](#9-aktualizace-38-na-active24-v382). Číslo `.1` označuje
vydání našeho image; interní verze UCM zůstává `3.8`.

**Pořadí práce:** publikovat image → vyzkoušet migraci na kopii → stáhnout
image na produkci → zastavit UCM a zálohovat → migrace 2.254.9 → druhá záloha
→ spustit fork 3.8 → ověřit funkce → obnovit provoz.

Vytvoření tohoto návodu nepublikuje image ani nemění produkční server.

## 1. Přidání Git tagu a publikace do GHCR

Provádějte v pracovním klonu repozitáře s oprávněním push do forku.
Na produkčním serveru Git nepotřebujete. Níže tagujeme konkrétní ověřený
commit, takže případné další změny v `main` nezmění obsah tohoto vydání.

Nejdříve ověřte vzdálený repozitář a načtěte jeho stav:

```bash
git remote get-url origin
git fetch origin --tags
git show --no-patch --oneline 4613abf68982e33c8e652998360bc8aa7c58f15a
git ls-remote origin 'refs/tags/active24-v3.8.1*'
git tag --list active24-v3.8.1
```

`origin` musí ukazovat na `norman67cz/ultimate-ca-manager`. Poslední dva
příkazy mají před prvním vydáním vrátit prázdný výstup. Pokud tag již existuje,
nepřepisujte jej: zkontrolujte jeho commit a již spuštěný workflow. Pro nové
vydání použijte nové číslo tagu a upravte podle něj i další příkazy.

Po úspěšném ověření vytvořte anotovaný tag a odešlete pouze tento tag:

```bash
git tag -a active24-v3.8.1 4613abf68982e33c8e652998360bc8aa7c58f15a \
  -m "ACTIVE24 fork based on UCM 3.8"
git push origin refs/tags/active24-v3.8.1
```

Pokud kterýkoliv příkaz selže, nejprve vyřešte chybu. Nepoužívejte `--force`.
GitHub Release není pro publikaci image nutný.

Workflow [Validate and build ACTIVE24 image](https://github.com/norman67cz/ultimate-ca-manager/actions/workflows/build-active24-image.yml)
se spustí při pushi tagu odpovídajícího `active24-v*`. Nová CI implementace vyžaduje
kompletní regresi stejného SHA, build jednoho kandidáta, image scan a jeho SQLite/PG smoke.
Publikace je uzavřena do schválení G09 a konfigurace publikační brány; podrobnosti jsou
v [provozním postupu CI/CD](ACTIVE24_CI.md). Historické tagy a SHA v příkladech této
migrační kapitoly znovu nevytvářejte. Nový release musí odkazovat na aktuální `main`
a použít nové schválené číslo. Zelený rehearsal není potvrzením publikace.

Historický workflow vytvářel následující tagy image:

```text
ghcr.io/norman67cz/ultimate-ca-manager-active24:active24-v3.8.1
ghcr.io/norman67cz/ultimate-ca-manager-active24:sha-4613abf68982
```

Nový publikační kontrakt zapisuje pouze schválený verzový tag `active24-vX.Y.Z`.
SHA alias se automaticky nevytváří, aby publikace nevyžadovala dva nezávislé
zápisy. Existující historické tagy se tím nemění; pro přesné připnutí lze použít
ověřený registry digest z publikační evidence.

PR spouští validaci podle rozsahu změny; běžný push do `main` ji neduplikuje.
Ruční spuštění z větve je pouze rehearsal (`publish=false`). `publish=true` z větve
je odmítnuto; publikovat lze jen ze schváleného nového ACTIVE24 tagu po všech gates.
Podrobnosti jsou v [definici workflow](../.github/workflows/build-active24-image.yml).
Současný workflow sestavuje pouze **linux/amd64**. Pro ARM server je potřeba
nejdříve doplnit a ověřit odpovídající build.

## 2. Příprava produkčního serveru před odstávkou

Pracujte ve stejném adresáři Compose projektu jako dosud. Pokud běžně
používáte `-f`, `--env-file` nebo `-p`, používejte stejné volby u všech
příkazů `docker compose` v tomto návodu. Změna názvu projektu může vytvořit
jiná, prázdná volume.

Po dokončení publikace stáhněte oba potřebné image:

```bash
docker pull ghcr.io/norman67cz/ultimate-ca-manager-active24:active24-v3.8.1
docker pull neyslim/ultimate-ca-manager:2.254.9
docker image inspect ghcr.io/norman67cz/ultimate-ca-manager-active24:active24-v3.8.1 \
  --format 'arch={{.Architecture}} revision={{index .Config.Labels "org.opencontainers.image.revision"}} digests={{json .RepoDigests}}'
```

Očekávaná architektura je `amd64`, revize
`4613abf68982e33c8e652998360bc8aa7c58f15a`. Uložte si také digest image.
Pokud GHCR hlásí nedostatečná oprávnění k soukromému balíčku, přihlaste se
pomocí `docker login ghcr.io` účtem/tokenem s právem číst tento balíček.

Před pokračováním:

- Zjistěte, zda používáte SQLite, nebo PostgreSQL, a skutečnou cestu k DB.
  Níže uvedené proveditelné migrační příkazy předpokládají **SQLite na
  `/opt/ucm/data/ucm.db` a jednu instanci UCM**. Produkční konfigurace nebyla
  v rámci přípravy tohoto návodu ověřena.
- Vyzkoušejte celý přechod na izolované kopii aktuálních dat a klíčů.
  Zkušební instance nesmí obsluhovat produkční ACME klienty ani spouštět
  produkční obnovy, DNS změny nebo webhooky.
- Zachovejte původní `UCM_DB_ENCRYPTION_KEY`, `KEY_ENCRYPTION_KEY` nebo
  `/etc/ucm/master.key`, session klíče a ostatní secrets. Pokud databázový
  klíč není nastaven explicitně, ověřte zachování odvozeného klíče z identity
  původního systému. Nově vygenerovaný klíč staré údaje nerozšifruje.
  Převod klíče popisuje [Admin Guide](ADMIN_GUIDE.md#environment-variables).
- Zajistěte místo na obě zálohy i automatickou kopii SQLite při přechodu na 3.x.
- Naplánujte odstávku klientů a automatických obnov. V HA zastavte všechny
  zapisující uzly; přechod 2.x → 3.x neprovádějte jako rolling update.

Povinná cesta databáze je **2.245 → 2.254 / 2.254.x → 3.8**. Přímý start 3.8
nad databází 2.245 je odmítnut. Nestačí změnit číslo verze nebo ručně označit
migrace za hotové. Není nutné postupně instalovat jednotlivé verze 3.x.
Viz [upstream postup pro 3.0](../UPGRADE.md#upgrading-to-v30).

## 3. Zastavení a úplná záloha SQLite instalace

Následující bloky provádějte v jednom Bash shellu; používají společné proměnné.
Při chybě nepokračujte dalším krokem. Pro kopírování souborů s původními
vlastníky mohou být potřeba oprávnění roota.

Ještě za běhu si uložte ID původního kontejneru a zkontrolujte připojené cesty:

```bash
UCM_OLD_CID=$(docker compose ps -q ucm)
test -n "$UCM_OLD_CID"
docker inspect "$UCM_OLD_CID" \
  --format '{{range .Mounts}}{{println .Destination "<-" .Source}}{{end}}'
docker compose exec -T ucm test -s /opt/ucm/data/ucm.db
```

Pokud ID chybí nebo soubor DB neexistuje, nejprve opravte výběr projektu/cesty.
Ověřte perzistenci **`/opt/ucm/data` i `/etc/ucm`**. Pokud nejsou oba adresáře
připojené jako volume/bind mount, nejprve připravte jejich zachování; níže
uvedené `--volumes-from` nepřenáší soubory z běžné zapisovatelné vrstvy kontejneru.
Také existující anonymní volume je nutné zachovat při následném recreate.

Zastavte provoz a vytvořte zálohu. Původní kontejner zatím nemažte:

```bash
docker compose stop ucm
umask 077
UCM_BACKUP_DIR="$PWD/backup-ucm-2.245-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$UCM_BACKUP_DIR/data" "$UCM_BACKUP_DIR/config"
docker cp -a "$UCM_OLD_CID":/opt/ucm/data/. "$UCM_BACKUP_DIR/data/"
docker cp -a "$UCM_OLD_CID":/etc/ucm/. "$UCM_BACKUP_DIR/config/"
docker inspect "$UCM_OLD_CID" --format '{{.Image}}' > "$UCM_BACKUP_DIR/image-id.txt"
test -s "$UCM_BACKUP_DIR/data/ucm.db"
```

Zálohujte také skutečně používané Compose soubory, `.env`, všechny `env_file`,
Docker secrets a případná další úložiště klíčů/HSM konfiguraci. Uchovejte je
mimo Git, s omezenými oprávněními, a zálohu zkopírujte i mimo tento server.
Původní image neodstraňujte; pro nezávislost na registru jej lze archivovat:

```bash
docker image save -o "$UCM_BACKUP_DIR/ucm-old-image.tar" \
  "$(cat "$UCM_BACKUP_DIR/image-id.txt")"
```

Kopie celých adresářů zahrnuje skryté soubory a existující SQLite WAL.
Samotná DB bez klíčů nestačí. Nepoužívejte `docker compose down -v`,
`docker volume prune` ani `--renew-anon-volumes`.

## 4. Mezikrok 2.254.9: pouze migrace databáze

Upstream image `neyslim/ultimate-ca-manager:2.254.9` neobsahuje váš ACTIVE24
provider. Použijeme pouze jeho migrační runner, bez webu a plánovače.
Původní UCM zůstává zastavené.

Vytvořte chráněný soubor `ucm-upgrade.env` z potřebných **stávajících**
proměnných a klíčů instalace, ve formátu `JMENO=hodnota` pro `docker --env-file`.
Soubor nesmí obsahovat nově vygenerované náhradní klíče ani se dostat do Gitu.
Připravte jej pomocí editoru s oprávněním `0600`; poté ověřte:

```bash
chmod 600 ./ucm-upgrade.env
```

`--volumes-from` připojí existující volume zastaveného kontejneru, ale nekopíruje
jeho prostředí. Přímé spuštění Python runneru obchází entrypoint image;
proto se cesta k DB předává jako **`DATABASE_PATH`**, nikoliv pouze
`UCM_DATABASE_PATH`. Pro tuto SQLite variantu explicitně vypínáme
`DATABASE_URL`, která by jinak měla přednost.

```bash
ucm_bridge() {
  docker run --rm --network none \
    --volumes-from "$UCM_OLD_CID" \
    --env-file ./ucm-upgrade.env \
    -e DATABASE_URL= \
    -e DATABASE_PATH=/opt/ucm/data/ucm.db \
    -w /opt/ucm/backend \
    --entrypoint /opt/ucm/venv/bin/python \
    neyslim/ultimate-ca-manager:2.254.9 migration_runner.py "$1"
}
ucm_bridge run && ucm_bridge status
```

Pokud DB používá jinou cestu, upravte ji v celém návodu včetně zálohování.
Po `run` musí být návratový kód nula. Ve výpisu `status` zkontrolujte správnou
databázi, úspěšně aplikované migrace a **Pending: 0**. Samotný nulový návratový
kód příkazu `status` není dostatečnou kontrolou.
Při selhání nepokračujte na 3.8 a nepoužívejte `mark-applied`.

Po úspěšném mezikroku vytvořte druhou zálohu, stále při zastavené aplikaci:

```bash
UCM_PIVOT_BACKUP_DIR="$PWD/backup-ucm-2.254.9-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$UCM_PIVOT_BACKUP_DIR/data" "$UCM_PIVOT_BACKUP_DIR/config"
docker cp -a "$UCM_OLD_CID":/opt/ucm/data/. "$UCM_PIVOT_BACKUP_DIR/data/"
docker cp -a "$UCM_OLD_CID":/etc/ucm/. "$UCM_PIVOT_BACKUP_DIR/config/"
```

První zálohu 2.245 zachovejte. Druhá ji nenahrazuje.

### Pokud používáte PostgreSQL

Nepoužívejte SQLite migrační blok beze změny. Zastavte všechny UCM uzly
zapisující do DB, zálohujte databázi pomocí `pg_dump` a samostatně data,
konfiguraci a klíče aplikace. Ověřte obnovitelnost dumpu na oddělené DB.

Runner 2.254.9 potřebuje v chráněném prostředí skutečnou `DATABASE_URL`,
oprávnění k migracím a síť s přístupem k PostgreSQL. Odstraňte tedy
`--network none`, explicitní `-e DATABASE_URL=` a SQLite `DATABASE_PATH`;
použijte odpovídající Docker síť a stávající DSN. Heslo nedávejte přímo do
příkazové řádky. Konkrétní síť a DSN závisejí na vašem nasazení.
Po úspěšném `run` a kontrole `status` pořiďte druhý dump před startem 3.8.

## 5. Úprava Compose a první start 3.8

Ve stávající službě `ucm` změňte image a doplňte souhlas s přechodem na major 3.
Toto je pouze výřez konfigurace: zachovejte všechna ostatní nastavení,
volume, porty, sítě a existující proměnné prostředí.

```yaml
services:
  ucm:
    image: ghcr.io/norman67cz/ultimate-ca-manager-active24:active24-v3.8.1
    environment:
      UCM_ACCEPT_MAJOR_UPGRADE: "3"
```

Pokud má vaše `environment` formát seznamu, doplňte místo mapového zápisu
položku `- UCM_ACCEPT_MAJOR_UPGRADE=3`. Nevytvářejte druhou sekci `environment`.
Před recreate se ujistěte, že nová konfigurace používá přesně původní datová
úložiště a původní `/etc/ucm`. Při převodu anonymního volume na explicitní
připojení použijte jeho zjištěný existující název, nikoliv nové prázdné volume.

```bash
docker compose config --quiet
docker compose up -d --no-deps --force-recreate ucm
docker compose logs --tail=200 -f ucm
```

První start provede migrace 3.x a může trvat déle. Vyčkejte na jejich dokončení;
opakované recreate během migrace nepomůže. `Ctrl+C` zde ukončí pouze sledování
logů. Poté zkontrolujte stav:

```bash
docker compose ps ucm
docker inspect "$(docker compose ps -q ucm)" --format '{{json .State.Health}}'
```

V logu nesmí zůstávat chyba migrace, dešifrování ani safe mode.
Pokud proces skončí s kódem 78, zjistěte příčinu v logu: typicky chybějící
souhlas s major upgradem, nedokončený mezikrok nebo odmítnutí migrace.
Neobcházejte kontrolu úpravou registru migrací.

## 6. Kontrola před obnovením provozu

- Health endpoint `/api/health` na vaší běžné adrese vrací verzi `3.8`;
  kontejner je zdravý, přihlášení, 2FA a oprávnění fungují.
- Počty CA, certifikátů a jejich vazby odpovídají inventáři před migrací.
- ACTIVE24 je dostupný mezi providery a otevře uložené přihlašovací údaje.
  Ověřte Test connection a vystavení i obnovu DNS-01 na vyhrazené testovací zóně.
- Při wildcard/apex challenge zůstávají cizí TXT hodnoty zachované;
  cleanup odstraní pouze vlastní tokeny.
- Local ACME vydá pro `pve01.homeland`, `host.lab.homeland` a `*.homeland`
  pod správnou CA. Samotné `homeland` a `evilhomeland` odmítne.
  Ověřte také vazby EAB účtů a jejich `allowed_domains`.
- Ověřte používané proxy, automatické obnovy a případné mTLS podle
  [poznámek k 3.8](../UPGRADE.md#upgrading-to-v38).

Teprve potom uvolněte přístup klientům a obnovte automatizace.

## 7. Návrat při problému

**Pouhá změna image zpět na 2.245 nestačí. Starší UCM nespouštějte nad DB
migrovanou na 3.x.**

1. Zastavte všechny procesy UCM a ostatní zapisující klienty.
2. Uchovejte neúspěšně migrovaná data a logy pro analýzu.
3. Pro návrat na 2.245 obnovte první zálohu, vytvořenou před mezikrokem 2.254.9:
   celý datový adresář, konfiguraci, klíče a původní prostředí. Obnovujte do
   čistých oddělených cest/volume; nepřekrývejte starou DB novějším WAL.
   U PostgreSQL obnovte odpovídající dump do čisté databáze.
4. Nastavte původní image
   `ghcr.io/norman67cz/ultimate-ca-manager-active24:active24-v2.245.1`
   nebo jeho uložený digest a připojte obnovená původní data a konfiguraci.
   Pokud image není dostupný, načtěte archiv přes `docker image load -i`.
5. Spusťte službu, ověřte zdraví, přihlášení a dešifrování údajů; až potom
   obnovte provoz. Změny vzniklé po okamžiku zálohy nebudou v obnovené DB.

## 8. Co bylo ověřeno při přípravě

Zachovány jsou ACTIVE24 DNS-01, mazání konkrétní TXT hodnoty, interní ACME
suffixy a EAB omezení i frontend sestavovaný ze stejné revize jako backend.
Podrobnosti: [implementace ACTIVE24](ACTIVE24_IMPLEMENTATION.md).

- Cílená lokální backendová sada: 520 prošlých testů.
- Cílená sada s PostgreSQL 16: 151 prošlých testů.
- Dodatečná sada ACME protokolu: 91 prošlých testů.
- [Sestavení a validace na sloučeném main](https://github.com/norman67cz/ultimate-ca-manager/actions/runs/48977867887)
  a [Tests & Quality Checks](https://github.com/norman67cz/ultimate-ca-manager/actions/runs/48977867904)
  skončily úspěšně.

Tyto kontroly nenahrazují zkoušku migrace vaší produkční DB. Živý ACTIVE24
provoz, vaše produkční konfigurace, HA a FIPS nebyly tímto ověřeny.

## 9. Aktualizace 3.8 na active24-v3.8.2

Toto vydání doplňuje podrobnosti validační chyby ACTIVE24 (HTTP 422) do logu
a chyby obnovy. Konkrétní důvod odmítnutí API se zjistí až při dalším pokusu.
Interní verze aplikace zůstává `3.8`; změna nepřidává databázovou migraci.
Pro již aktualizovanou instalaci 3.8 se mezikrok 2.254.9 neopakuje.

### Publikace po merge PR

Nejprve vyčkejte na úspěšné CI a slučte PR s diagnostikou do `main`.
Tag vytvořte až nad commitem obsahujícím tuto změnu. V pracovním klonu:

```bash
git fetch origin main --tags
git log -3 --oneline origin/main
git ls-remote origin 'refs/tags/active24-v3.8.2*'
git tag --list active24-v3.8.2
```

Ověřte, že poslední změny obsahují sloučený PR s diagnostikou a že tag ještě
neexistuje lokálně ani na GitHubu. Pokud existuje, nejprve ověřte jeho obsah;
nepřepisujte jej a neposouvejte pomocí `--force`.

```bash
UCM_RELEASE_COMMIT=$(git rev-parse origin/main)
git tag -a active24-v3.8.2 "$UCM_RELEASE_COMMIT" \
  -m "ACTIVE24 3.8: DNS validation error diagnostics"
git push origin refs/tags/active24-v3.8.2
```

Push tagu automaticky spustí publikaci přes workflow
[Validate and build ACTIVE24 image](https://github.com/norman67cz/ultimate-ca-manager/actions/workflows/build-active24-image.yml).
Vyčkejte na jeho úspěšné dokončení. Výsledný image:

```text
ghcr.io/norman67cz/ultimate-ca-manager-active24:active24-v3.8.2
```

### Nasazení na stávající produkci 3.8

Stáhněte image ještě před odstávkou:

```bash
docker pull ghcr.io/norman67cz/ultimate-ca-manager-active24:active24-v3.8.2
```

Proveďte zálohu současné databáze, konfigurace a klíčů postupem odpovídajícím
vašemu nasazení. SQLite kopírujte po zastavení všech zapisujících procesů;
u PostgreSQL použijte konzistentní dump. Zachovejte původní image pro návrat.

Ve stávajícím Compose změňte pouze hodnotu `image` služby `ucm`:

```yaml
image: ghcr.io/norman67cz/ultimate-ca-manager-active24:active24-v3.8.2
```

Použijte původní Compose projekt, volume a klíče, poté spusťte:

```bash
docker compose config --quiet
docker compose up -d --no-deps --force-recreate ucm
docker compose ps ucm
docker compose logs --tail=100 ucm
```

Po zdravém startu proveďte jeden ruční pokus o obnovu dotčené objednávky
v UCM. Při dalším odmítnutí hledejte za `HTTP 422` konkrétní pole a důvod
validace. Přihlašovací údaje a odeslaný TXT token provider maskuje.
Stávající TXT záznamy nemažte bez ověření, ke kterým objednávkám patří.

Samotný merge tohoto PR image nepublikuje ani nenasadí. Publikaci spustí
teprve odeslání tagu; produkční nasazení je samostatný krok výše.
