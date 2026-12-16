# ACTIVE24 3.8.3: WebAuthn timeout, ověření a nasazení

Stav: PR s opravou je sloučený. Uživatel potvrdil otestování Firefoxu, Safari,
timeoutu a YubiKey; ostatní manuální scénáře nebyly otestovány. Navržený image:
`ghcr.io/norman67cz/ultimate-ca-manager-active24:active24-v3.8.3`.
Interní UCM `VERSION` zůstává `3.8`. Tag ani finální image tento dokument nevydává.

Zdrojový repozitář podle Git remote je
[norman67cz/ultimate-ca-manager](https://github.com/norman67cz/ultimate-ca-manager).
`ultimate-ca-manager-active24` je název GHCR balíčku. Výchozí tag
`active24-v3.8.2` ukazuje na commit `a145588ff472e99c34809b292eab6d951bcd730d`.
Pracovní větev: `fix/webauthn-authentication-timeout`.

## 1. Analýza a původ chyby

Zdroj funkce `getAssertion()` je
[`frontend/src/services/auth-methods.service.js`](../frontend/src/services/auth-methods.service.js).
Pevné hodnoty `timeout: 10000` a `setTimeout(..., 12000)` pocházejí z upstream
commitu [a70d8512d](https://github.com/NeySlim/ultimate-ca-manager/commit/a70d8512d1f9b21853fcbe8f5a21aae471e20ce8)
z 29. 1. 2026, `fix(e2e): Fix E2E tests for WebAuthn timeout and login flow`.
Commit výslovně přidával 12sekundový abort a upravoval E2E testy, aby čekaly
na WebAuthn timeout a následně přihlašovaly heslem. Soubor se tehdy jmenoval
`authMethods.service.js`. Později byl přejmenován a společný kód vyčleněn
do `getAssertion()`.

Obě hodnoty jsou přítomné v upstream tagu `v3.8`; ACTIVE24 fork tuto službu
oproti upstream 3.8 před opravou neměnil. Naměřený `AbortError` po 12 sekundách
odpovídá časovači aplikace, ještě před odesláním `verify`.

Rozsah kontroly:

| Místo | Zjištění |
|---|---|
| `auth-methods.service.js` | Jediné `navigator.credentials.get()` v aplikačním zdroji; společné pro login, unlock, login 2FA a unlock 2FA. |
| `account.service.js` | Jediné `navigator.credentials.create()`; registrace předává timeout serveru s fallbackem 60 s, bez pevného 10/12sekundového abortu. Beze změny. |
| `LoginPage.jsx` | Tři chybové větve pro login, unlock a druhý faktor chybně slučovaly přerušení a `NotAllowedError` pod „cancelled“. |
| Automatický start | Aktuální LoginPage WebAuthn při otevření nespouští. Uložená preference jen umístí tlačítko klíče první. Automatické mTLS přihlášení je jiný mechanismus. |
| Ostatní `AbortController` | Obnova spojení a sledování zdraví aplikace, nikoliv další WebAuthn časovače. Beze změny. |
| Existující testy | Backend testuje WebAuthn/UV/replay/čítadla, frontend login/unlock/2FA, E2E registraci a 2FA s virtuálním klíčem. Přímá regresní sada časovače v této službě chyběla. |

Server v `backend/services/webauthn_service.py` ukládá challenge s platností
**5 minut** (`CHALLENGE_TIMEOUT_MINUTES = 5`). Knihovna pro autentizační options
vrací timeout **60000 ms**; serverová platnost se touto opravou neprodlužuje.
Při ověření zůstávají kontroly challenge, jejího typu a vazby na uživatele/session,
RP ID, origin, podpisu, user presence/verification a sign counter. Úspěšně
použitá challenge se odstraní.

## 2. Implementace a chyby

Frontend použije kladný konečný číselný `options.timeout`; při chybějící nebo
neplatné hodnotě použije **60000 ms**. Stejnou hodnotu předá do `publicKey.timeout`
a nouzový `AbortController` nastaví na **timeout + 2000 ms**. Pro běžný požadavek
je to **60 s / 62 s**. `finally` vždy odstraní časovač, i při chybě.

Převody Base64URL, `allowCredentials`, RP ID, `userVerification`, extensions,
serializace assertion a následné volání `verify` zůstávají zachované.

| Zjištěný stav | Zobrazení |
|---|---|
| Vypršel vlastní nouzový časovač | `TimeoutError`, lokalizované hlášení o vypršení času a možnosti opakovat. |
| Jiný `AbortError` | Lokalizované hlášení o přerušení; bez tvrzení, že uživatel klikl na Zrušit. |
| `NotAllowedError` | Lokalizované hlášení zahrnující zrušení, timeout nebo nemožnost dokončit operaci. |
| Odmítnutí serverovým `verify` | Původní zpracování serverové chyby; neoznačuje se za zrušení podle slova v textu. |
| Další chyby, například nesprávný origin | Původní zpracování chyby, bez obcházení ověření. |

[WebAuthn specifikace](https://www.w3.org/TR/webauthn-3/) definuje klientský timeout
jako doporučení pro prohlížeč. `NotAllowedError` neposkytuje spolehlivé rozlišení
zrušení, vypršení času a nedostupného vhodného klíče; aplikace tyto příčiny nehádá.
Nové zprávy jsou doplněny do všech deseti existujících jazyků UI.

## 3. Bezpečnost a kompatibilita

- Backend, databázové schéma, uložené registrace klíčů a kryptografické ověřování
  se nemění. Existující YubiKey se znovu neregistrují.
- Passwordless přihlášení a passkey unlock nadále požadují serverové
  `userVerification: required`. Dosavadní politika druhého faktoru po hesle
  používá `preferred`; oprava ji ponechává beze změny a žádný požadavek nesnižuje.
- Heslo, TOTP, LDAP, mTLS ani pravidla 2FA se nemění. Jediná společná změna UI
  v těchto cestách je hlášení chyby při použití WebAuthn jako druhého faktoru.
- CA, certifikáty, privátní klíče, DNS provider a automatické obnovy se nemění.
- Sestavený JavaScript se generuje standardním buildem; ruční editace bundle
  není součástí opravy.

## 4. Automatizované ověření

| Kontrola | Výsledek |
|---|---|
| Kompletní frontend `npm test -- --run` | PASS: 9432 testů, 855 souborů. |
| Nové service/error testy s fake timers | PASS: 49 testů včetně všech čtyř autentizačních cest. |
| Cílené UI testy login/unlock/2FA/rate limiting | PASS: 43 testů, včetně nových hlášení a opakování. |
| `npm run lint` | PASS: 0 chyb, 113 varování v repozitáři. |
| `npm run check:i18n` | PASS: všech 10 jazyků. |
| `node --check` změněných JS modulů | PASS. |
| Type checking | N/A: projekt je JS/JSX; nemá `tsconfig` ani typecheck skript. Lint a build nenahrazují statickou typovou kontrolu. |
| Relevantní backendová sada | PASS: 371 testů, 63 přeskočeno, 353 varování; WebAuthn, heslo, TOTP, LDAP a zamykání/odemykání. |
| Produkční frontend build | PASS: Vite build a prerender 165 stránek příručky. |
| Browserové E2E s virtuálním autentizátorem | LOKÁLNĚ BLOKOVÁNO: download Chromium 159.0.8154.6 opakovaně překročil 30 s; testy se nespustily. Izolovaná aplikace předtím byla healthy. Ověřit výsledek E2E v CI. |
| Standardní Docker build | PASS: lokální `ucm-active24:webauthn-timeout-test`, bez push do registru. |
| Izolovaná zkouška rollbacku | PASS: 3.8.2 → kandidát → 3.8.2 se stejnou DB, konfigurací a ES256 registrací; health a kryptografické přihlášení prošly ve všech třech krocích. |
| Safari/Firefox s fyzickým YubiKey | OTESTOVÁNO uživatelem; potvrzen také test timeoutu. Ostatní manuální scénáře netestovány; viz protokol. |

Rollback byl ověřen s novou SQLite DB a softwarovým ES256 klíčem registrovaným
přes skutečné API původního image 3.8.2. V každém kroku `start` vracel timeout
60000 a UV `required`; podepsaná assertion prošla serverovým `verify`.
Počet klíčů zůstal 1 a `sign_count` vzrostl 1 → 2 → 3. Kontejnery a testovací
data byly po testu odstraněny. Nejde o fyzický test YubiKey ani o test produkční DB.
Původní image měl digest
`sha256:d5abb0273c02464077849055748f3db6f2c7b9457e41a3b4c90e75655a3fc19f`.
Lokální kandidát měl image ID
`sha256:0a2cfc2dcd4e409498ab351179e9cc9ecae3695f76e4016d76fcfada3c67f886`;
byl sestaven z pracovního stromu s označením `working-tree-webauthn-timeout`.
Finální image po schválení sestaví workflow z commitu označeného tagem.

Reprodukce hlavních kontrol (Python závislosti v aktivním testovacím prostředí):

```bash
npm --prefix frontend test -- --run
npm --prefix frontend run lint
npm --prefix frontend run check:i18n
npm --prefix frontend run build
# Samostatné browserové ověření vyžaduje dostupný download Chromium:
bash scripts/ci/e2e.sh security-key.spec.ts auth.spec.ts --project=chromium
```

Fake timers ověřují také timeouty 90/120 s, neplatné hodnoty, absenci abortu
po původních 12 s, dokončení po 15/30/45 s, úklid časovače při úspěchu i chybě,
servery odmítnuté assertion, zachování `userVerification` a serializace a nový
pokus po timeoutu. Žádné skutečné přihlášení uživatele ani produkční data se
při automatizovaných testech nepoužívají.

Standardní CI běží na PR přes existující `.github/workflows/tests.yml` a
`.github/workflows/build-active24-image.yml`. PR sestavuje ACTIVE24 image bez
push do GHCR. Finální publikaci spouští až push tagu `active24-v*`.

## 5. Změněné soubory

- `frontend/src/services/auth-methods.service.js`: timeout a rozlišení vlastního abortu.
- `frontend/src/lib/webauthnError.js`: společné mapování chyb na lokalizační klíče.
- `frontend/src/pages/LoginPage.jsx`: hlášení pro login, unlock a WebAuthn 2FA.
- `frontend/src/i18n/locales/{de,en,es,fr,it,ja,pt,ru,uk,zh}.json`: tři nové zprávy.
- `frontend/src/services/__tests__/auth-methods.webauthn.test.js`: fake timers,
  serializace a volání start/verify.
- `frontend/src/lib/__tests__/webauthnError.test.js`: rozlišení chyb.
- `frontend/src/pages/__tests__/LoginPage.{frame,unlock,twoFactorKey,rateLimitMethods}.test.jsx`:
  UI regresní testy.
- `CHANGELOG.md`: poznámka k opravě.
- Tento dokument a odkaz v `docs/ACTIVE24_UPGRADE_3.8.md`.

## 6. Akceptace kandidáta před schválením

Nejdříve ověřte CI a spusťte kandidátní build z PR na izolované kopii nasazení
se stejným TLS origin a RP ID `ucm.homeland`. Přístup přesměrujte pouze na
zkušebním klientovi; neměňte produkční DNS. Klon nesmí spouštět skutečné ACME
obnovy ani jiné produkční automatizace. Pro ověření existující registrace
musí být zachovaná kopie DB, konfigurace a potřebných klíčů.

Kandidáta lze sestavit standardním Dockerfile z konkrétního commitu PR lokálně
pod nepublikovaným názvem, například `ucm-active24:webauthn-timeout-test`.
Výsledky níže zapisuje uživatel až po skutečném provedení. Tento testovací image
není finální vydání `active24-v3.8.3`.

## 7. Publikace a produkční aktualizace po schválení

Následující příkazy jsou návod pro uživatele. Merge, push finálního tagu ani
produkční recreate nebyly provedeny v rámci přípravy opravy.

Po úspěšném CI, manuální akceptaci a schválení slučte PR. V pracovním klonu
ověřte, že `origin/main` obsahuje opravu a že tag `active24-v3.8.3` ještě neexistuje:

```bash
git fetch origin main --tags
git log -3 --oneline origin/main
git ls-remote origin 'refs/tags/active24-v3.8.3*'
git tag --list active24-v3.8.3
```

Teprve potom vytvořte tag nad ověřeným commitem a odešlete jej:

```bash
git tag -a active24-v3.8.3 origin/main \
  -m "ACTIVE24 3.8: respect server-provided WebAuthn timeout"
git push origin refs/tags/active24-v3.8.3
```

Nepřepisujte existující tag. Vyčkejte na zelený publikační workflow
[Validate and build ACTIVE24 image](https://github.com/norman67cz/ultimate-ca-manager/actions/workflows/build-active24-image.yml).
Image se sestavuje pro `linux/amd64`.

Na produkci používejte stejný Compose projekt, adresář, `-f` a `--env-file`
parametry jako dosud. Před odstávkou stáhněte image:

```bash
docker pull ghcr.io/norman67cz/ultimate-ca-manager-active24:active24-v3.8.3
docker image inspect ghcr.io/norman67cz/ultimate-ca-manager-active24:active24-v3.8.3 \
  --format 'revision={{index .Config.Labels "org.opencontainers.image.revision"}} digests={{json .RepoDigests}}'
```

Ověřte revizi a zapište digest. Uchovejte image/digest `active24-v3.8.2`.
Zálohujte Compose a secrets, celé `/etc/ucm` a data; SQLite kopírujte po zastavení
všech zapisujících procesů, PostgreSQL zálohujte konzistentním dumpem.
Podrobnosti jsou v [návodu k upgradu](ACTIVE24_UPGRADE_3.8.md).
Tento patch nevyžaduje migraci přes 2.254 ani opětovnou registraci YubiKey.

Ve stávající službě `ucm` změňte pouze image na:

```yaml
image: ghcr.io/norman67cz/ultimate-ca-manager-active24:active24-v3.8.3
```

Pak spusťte:

```bash
docker compose config --quiet
docker compose up -d --no-deps --force-recreate ucm
docker compose ps ucm
docker compose logs --tail=100 ucm
```

Obnovte přihlašovací stránku, aby prohlížeč načetl nový hashovaný bundle.
Ověřte `/api/health`, přihlášení a odemknutí. V DevTools má nový WebAuthn požadavek
obsahovat `timeout: 60000`, původní RP ID a odpovídající `userVerification`.
Po úspěšném podpisu musí následovat `verify` a úspěšná serverová odpověď.

## 8. Rollback na active24-v3.8.2

Jde o frontendový patch nad stejným backendem a schématem 3.8. Při problému
s novým UI vraťte image služby `ucm` na původní uložený digest nebo tag:

```yaml
image: ghcr.io/norman67cz/ultimate-ca-manager-active24:active24-v3.8.2
```

```bash
docker compose pull ucm
docker compose config --quiet
docker compose up -d --no-deps --force-recreate ucm
docker compose ps ucm
docker compose logs --tail=100 ucm
```

Zachovejte stejná volume, secrets a nastavení. Obnovte stránku, ověřte login,
2FA, odemknutí a dostupnost stávajících registrací klíčů. Návrat obnoví i původní
12sekundové omezení; pro nouzový přístup používejte pouze přihlašovací metody
povolené vaší politikou. Rutinní návrat tohoto patche nevyžaduje obnovu DB.
Pokud je nezávisle poškozená DB nebo konfigurace, zastavte zapisující procesy
a obnovte konzistentní kompletní zálohu do čistých úložišť podle hlavního návodu.
Nikdy nepoužívejte `down -v` ani nemažte registrace klíčů jako součást rollbacku.

## 9. Manuální akceptační protokol

Aktualizace podle zprávy uživatele ze **13. 12. 2026**:
„otestováno firefox, safari, timeout, yubikey ostatní netestováno“.

| Oblast | Stav potvrzený uživatelem |
|---|---|
| Firefox | OTESTOVÁNO |
| Safari | OTESTOVÁNO |
| Timeout | OTESTOVÁNO |
| Fyzický YubiKey | OTESTOVÁNO |
| Ostatní manuální scénáře | NETESTOVÁNO |

Konkrétní prodlevy při zadání PIN (15/30/45 s), přesný naměřený timeout ani
síťový záznam `verify` nebyly samostatně doloženy. Souhrnné potvrzení výše proto
neoznačuje všechny podrobné scénáře za PASS. Automatizované výsledky v sekci 4
zůstávají samostatným záznamem.

Prostředí podle zadání: AlmaLinux 10.2, nginx:alpine, macOS 26.7.3,
Safari 27.2 a Firefox, fyzický YubiKey FIDO2, RP ID `ucm.homeland`.
Doplňte skutečnou verzi Firefoxu, model/firmware klíče, commit/digest kandidáta,
datum, testujícího a případné odchylky prostředí.

Prodlevy měřte od zavolání `navigator.credentials.get()`, nikoliv až od
zobrazení PIN dialogu. K úspěchu zaznamenejte odeslaný `verify`, jeho úspěšnou
odpověď a otevření/odemknutí relace. PIN, soukromé klíče, cookies ani celé
assertion nevkládejte do reportu.

| ID | Test | Očekávání | Skutečný výsledek / důkaz |
|---|---|---|---|
| YK.11.01 | Safari, PIN okamžitě | Úspěch + verify | Safari/YubiKey OTESTOVÁNO; okamžité zadání PIN a verify samostatně nepotvrzeny |
| YK.11.02 | Safari, PIN po 15 s | Úspěch + verify | NEPROVEDENO |
| YK.11.03 | Safari, PIN po 30 s | Úspěch + verify | NEPROVEDENO |
| YK.11.04 | Safari, PIN po 45 s | Úspěch + verify | NEPROVEDENO |
| YK.11.05 | Firefox, PIN okamžitě | Úspěch + verify | Firefox/YubiKey OTESTOVÁNO; okamžité zadání PIN a verify samostatně nepotvrzeny |
| YK.11.06 | Firefox, PIN po 15 s | Úspěch + verify | NEPROVEDENO |
| YK.11.07 | Firefox, PIN po 30 s | Úspěch + verify | NEPROVEDENO |
| YK.11.08 | Firefox, PIN po 45 s | Úspěch + verify | NEPROVEDENO |
| YK.11.09 | Vypršení času | Ukončení, odpovídající hlášení, bez verify | OTESTOVÁNO uživatelem; konkrétní čas, hlášení a verify samostatně nezaznamenány |
| YK.11.10 | Ruční zrušení | Návrat, možnost opakovat, bez verify | NEPROVEDENO |
| YK.11.11 | Opakování po timeoutu | Nová challenge, úspěch + verify | NEPROVEDENO |
| YK.11.12 | Automaticky zahájený login | Prověřit skutečnou cestu; aktuální UI jej samo nespouští | NEPROVEDENO; případné N/A musí potvrdit uživatel |
| YK.11.13 | Ručně zahájený login | Úspěch + verify | NEPROVEDENO |
| YK.11.14 | Odemknutí YubiKey | Úspěch + unlock verify | NEPROVEDENO |
| YK.11.15 | Heslo + YubiKey 2FA | Úspěch dle stávající politiky + 2FA verify | NEPROVEDENO |
| YK.11.16 | Heslo + TOTP | Úspěch, žádná změna politiky | NEPROVEDENO |
| YK.11.17 | Heslo dle politiky | Úspěch / vynucení 2FA dle účtu | NEPROVEDENO |
| YK.11.18 | Registrace dalšího klíče | Úspěch, nový klíč funguje | NEPROVEDENO |
| YK.11.19 | Existující registrace | Fungují bez opětovné registrace | NEPROVEDENO |
| YK.11.20 | Audit Log | Serverem dokončené ověření zaznamenané; zrušení před verify nelze vydávat za serverové selhání | NEPROVEDENO |

Doplňkové provozní kontroly: LDAP přihlášení; izolovaný návrat na image 3.8.2;
počty a funkčnost registrací před/po návratu; dostupnost zálohy.

PR s opravou: **SLOUČENÝ**. Manuální akceptace: **ČÁSTEČNĚ OTESTOVÁNO**
v rozsahu Firefox, Safari, timeout a YubiKey. Ostatní manuální testy jsou
**NETESTOVÁNY**; úplná manuální Definition of Done tímto záznamem není potvrzena.
