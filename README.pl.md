# OwlManager76

[English](README.md) | **Polski**

**Menedżer modów, kolejności ładowania BA2 i ustawień INI do Fallout 76** na Windows i Linuksa: podgląd wyglądu gry na żywo, tryb łatwy i zaawansowany, profile dla różnych wersji gry oraz Web Studio, które działa w przeglądarce bez instalacji.

- **Strona i pliki do pobrania:** <https://f76.online/pl/>
- **Web Studio bez instalacji:** <https://f76.online/pl/app/>
- **Wersja:** `1.4.3 Beta` (`10.4.3`)
- **Licencja:** [GNU GPL v3.0 lub nowsza](LICENSE)

---

## Możliwości

- **Tryb łatwy i zaawansowany:** proste presety z ikonami na początek oraz pełna lista ustawień INI z sortowaniem, wyszukiwaniem i zalecanymi wartościami (`OPTYMALNE` / `UWAGA` / `RYZYKO`).
- **Samouczek:** cztery krótkie części przy pierwszym uruchomieniu mówią, czym są ustawienia INI, i pokazują, co zmienia preset Polecane. Przycisk Samouczek u góry otwiera go ponownie.
- **Podgląd wyglądu Fallout 76 na żywo:** przed zapisem zobaczysz pole widzenia, jakość cieni, światło wolumetryczne, mgłę, trawę, głębię ostrości, rozmycie ruchu, wyświetlacz pancerza wspomaganego, Quick-Boya i kolory Pip-Boya.
- **Wybór plików modów i instalacja archiwów:** obsługa `.ba2`, `.zip`, `.7z` i `.rar`, także z zagnieżdżonymi folderami `Data/` i `Strings/`, z automatyczną kopią zapasową plików i konfiguracji oraz przywracaniem.
- **Profile dla różnych wersji gry:** automatyczne wykrywanie **Steam** (także innych bibliotek z `libraryfolders.vdf`), **Xbox / Game Pass** (`Project76*.ini`), **Steam PTS** oraz **Linuksa z Protonem i Vulkanem** (`compatdata` i konfiguracja DXVK).
- **Edycja INI z zachowaniem komentarzy:** bezpieczny zapis z kopią zapasową dla plików `*Custom.ini` i `*Prefs.ini` oraz kontrola powtórzeń i kolejności w `sResourceIndexFileList`.
- **Nexus Mods, jeśli chcesz:** bezpośrednie pobieranie po podaniu `NEXUS_API_KEY` albo pobieranie w przeglądarce bez klucza API.
- **Powiadomienia o aktualizacjach modów:** lista zainstalowanych modów, które mają nowszy plik na Nexusie. Osobno decydujesz o aktualizacji aplikacji, listy modów i każdego moda. Klucz API nie jest potrzebny.
- **Wydajność i poprawki (Windows):** profil sterownika NVIDIA dla Fallout 76 z możliwością cofnięcia, czyszczenie pamięci podręcznej shaderów, porady o nakładkach, opcjonalny zegar systemowy 0,5 ms i odnośnik do programu Stuttometer. Aplikacja nie zmienia plików gry, gdy gra jest uruchomiona.
- **Ochrona przed awariami D3D11 (Windows):** wbudowany moduł diagnostyczny dla awarii Fallout 76 / xScal, kolizji hooków D3D11/DXGI, kolidujących nakładek, usług audio OSD, kontroli bibliotek proxy i architektury PE wtyczek, korelacji dziennika zdarzeń Windows, odwracalnych poprawek z podglądem (dry run) i podniesieniem uprawnień UAC, śledzenia na żywo podczas uruchamiania gry, eksportu raportu i samodzielnego panelu TUI.
- **Optymalizator systemu Windows (Windows):** audyt sprzętu i BIOS-u tylko do odczytu (ocena wieku BIOS-u i płyty głównej, kontrola wieku sterowników chipsetu/Wi-Fi/GPU/audio, nierozwiązane błędy PnP, wykrywanie wyłączonego XMP/DOCP/EXPO, status Resizable BAR, temperatury CPU/GPU/SMART i throttling Event ID 37), skaner największych katalogów, bezpieczny TRIM NTFS (chroni partycje EFI/ESP oraz Unknown/Linux), bezpieczne odzyskiwanie miejsca oraz odwracalne poprawki wydajności i powłoki Windows 11 w stylu StartAllBack.
- **Kolekcje Nexus Mods:** przeglądanie kolekcji Fallout 76 (`★ Kolekcje`) i otwieranie ich listy modów bezpośrednio w przeglądarce; przestarzałe mody i treści dla dorosłych są domyślnie widoczne.
- **Po polsku i po angielsku:** aplikacja, strona i Web Studio są w całości dostępne w obu językach, z polskimi nazwami z samej gry. Domyślny jest angielski. Język zmienisz na dole okna aplikacji lub w menu strony.
- **Aktualizacje przez HTTPS:** weryfikacja SHA-256, opcjonalny podpis HMAC-SHA256, ochrona przed złośliwymi archiwami oraz kopia zapasowa z możliwością cofnięcia.

---

## Pobieranie i instalacja

### Windows (10 / 11 x64)

1. **Wersja przenośna ZIP (zalecana):** pobierz `OwlManager76-10.4.3-windows-x64.zip` ze strony [f76.online](https://f76.online/pl/#download) lub z wydań na GitHubie, rozpakuj do wybranego folderu i uruchom `OwlManager76.exe`.
2. **Instalator (`.exe`):** pobierz `OwlManager76-10.4.3-windows-installer.exe` (Inno Setup 6, nie wymaga uprawnień administratora). Tryb przenośny włączysz polem wyboru lub poleceniem:
   ```powershell
   .\OwlManager76-10.4.3-windows-installer.exe /VERYSILENT /DIR="D:\Tools\OwlManager76" /PORTABLE /TASKS=""
   ```
3. **Sprawdzenie SHA-256 (PowerShell):**
   ```powershell
   Get-FileHash .\OwlManager76-10.4.3-windows-x64.zip -Algorithm SHA256
   ```

> **Brak podpisu cyfrowego:** dopóki aplikacja nie jest podpisana, Windows SmartScreen lub przeglądarka mogą ostrzegać, że plik `.exe` jest rzadko pobierany albo pochodzi od nieznanego wydawcy. Porównaj sumę SHA-256 z plikiem `SHA256SUMS.txt` na stronie wydania lub użyj wersji przenośnej ZIP.

### Linux / Steam Deck / Bazzite / systemy niezmienne

- **Instalator jednym kliknięciem (`.run`):** pobierz `OwlManager76-10.4.3-linux.run`, oznacz jako wykonywalny i uruchom. Przed rozpakowaniem sprawdza SHA-256 i tworzy skrót `.desktop`, bez uprawnień administratora i bez `rpm-ostree`.
- **Wersja przenośna (`.tar.gz`):** rozpakuj `OwlManager76-10.4.3-linux.tar.gz` i uruchom `./launch_linux.sh`.
- **Skrypt instalacyjny przez HTTPS:**
  ```bash
  curl --proto '=https' --tlsv1.2 -sSf https://f76.online/install.sh | bash
  ```

### Uruchamianie z kodu źródłowego

Wymaga Pythona 3.11–3.13 (dla tych wersji są gotowe pakiety PyQt6).

```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux / macOS:
source .venv/bin/activate

pip install -r requirements.txt
python main.py
```

Opcjonalne zmienne środowiskowe:

| Zmienna | Do czego służy |
| :--- | :--- |
| `NEXUS_API_KEY` | Klucz API Nexus Mods (lepszy sposób niż zapis w ustawieniach aplikacji) |
| `OWLMANAGER_HOME` | Inny folder na dane, konfigurację i dzienniki, dla w pełni przenośnej instalacji |
| `OWLMANAGER_BA2_DIR` | Opcjonalny folder z własnymi plikami `ba2_engine.py` / `ba2_studio.py`, używanymi zamiast wbudowanych narzędzi BA2 |
| `OWLMANAGER_PYTHON` | Python używany przez `launch_linux.sh` |
| `OWLMANAGER_UPDATE_SECRET` | Sekret HMAC-SHA256 do sprawdzania manifestów aktualizacji |

---

## Testy

```bash
QT_QPA_PLATFORM=offscreen python -m unittest discover -s tests -v
python scripts/verify_site.py --static-only
python scripts/verify_app.py --static-only
```

### Tłumaczenia

Tekst angielski w kodzie jest kluczem. Polskie teksty aplikacji są w `owlmanager76/locale/pl.json`, a strony w `scripts/site_pl.json`. Po zmianie tekstu uruchom:

```bash
python scripts/check_translations.py   # teksty aplikacji bez polskiego tłumaczenia
python scripts/build_site_pl.py        # tworzy site/pl/ na podstawie angielskich stron
```

---

## Zasady podpisywania kodu

Bezpłatny podpis kodu zapewnia [SignPath.io](https://about.signpath.io/), a certyfikat [SignPath Foundation](https://signpath.org/) *(wniosek w toku, działa po wydaniu certyfikatu)*.

- Pliki wydań powstają z tego publicznego repozytorium w GitHub Actions (`.github/workflows/release.yml`).
- Do podpisu trafiają tylko oficjalne pliki OwlManager76 zbudowane z oznaczonych wersji.
- Role, pochodzenie i zakres plików opisuje [CODE_SIGNING.md](CODE_SIGNING.md) (po angielsku).

## Prywatność

- OwlManager76 **nie zbiera telemetrii ani statystyk i nie wysyła raportów o błędach**.
- Konfiguracja, kopie zapasowe, dzienniki i pliki modów zostają na Twoim komputerze (foldery użytkownika Windows lub ścieżki XDG, a w trybie `.portable` folder aplikacji).
- Aplikacja łączy się z `https://f76.online`, aby sprawdzić swoje aktualizacje, oraz z Nexus Mods, aby przeglądać i pobierać mody i sprawdzać ich aktualizacje. Sprawdzanie modów wysyła do Nexus Mods numery ID zainstalowanych modów. Przy uruchamianiu aplikacja sprawdza aktualizacje tylko wtedy, gdy to włączysz. NVIDIA Profile Inspector jest pobierany z GitHuba, gdy pierwszy raz zastosujesz ustawienia sterownika NVIDIA.

## Bezpieczeństwo i współpraca

Te dokumenty są po angielsku:

- Zgłaszanie luk w zabezpieczeniach: [SECURITY.md](SECURITY.md)
- Zasady współpracy i pull requestów: [CONTRIBUTING.md](CONTRIBUTING.md)
- Historia zmian: [CHANGELOG.md](CHANGELOG.md)

## Licencja

OwlManager76 jest dostępny na licencji **GNU General Public License v3.0 lub nowszej** (`GPL-3.0-or-later`). Pełny tekst: [LICENSE](LICENSE). Samodzielne wersje zawierają PyQt6 (GPL v3) i Pillow.
