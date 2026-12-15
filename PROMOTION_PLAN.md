# Plan widoczności i promocji

Dokument roboczy dla osoby pomagającej od strony marketingu / SEO. Checkboxy
odhaczamy w repo — ten plik jest źródłem prawdy o postępie. Stan opisany
poniżej: **25 listopada 2026**.

---

## 1. Czym jest projekt

**Mapa i ranking szkół podstawowych w województwie mazowieckim** na podstawie
wyników egzaminu ósmoklasisty (dane OKE Warszawa, lata 2021–2026, 1743 szkoły).

- Strona: https://szkolypodstawowemazowieckie.pl/ (dawny adres
  https://herbakamil.github.io/compare-primary-schools-mazowieckie/
  przekierowuje na nowy)
- Kod i dane: https://github.com/herbakamil/compare-primary-schools-mazowieckie

Stack: strona w pełni statyczna (HTML + vanilla JS + Leaflet), hostowana za
darmo na GitHub Pages, bez backendu. Dane odświeżane raz w roku (lipiec–sierpień,
po publikacji wyników przez OKE).

**Wyróżniki względem konkurencji** (te same, co w sekcji „Główne cechy
naszego serwisu" na stronie „O serwisie" — tam jest ich źródło):

- tylko województwo mazowieckie;
- średnia z możliwie dużej liczby lat (aby wynik szkoły nie skakał mocno
  rok do roku);
- stara się podać wyniki możliwie dużej liczby szkół (nawet jeśli w danym
  roku nie było egzaminów), więc większe pokrycie niż w innych serwisach;
- zamiast średniej używa minimum z 3 przedmiotów (aby średnia nie ukryła
  tego, że dana szkoła jest słaba w jednej z dziedzin);
- stara się pokazać, jak zmieniają się wyniki szkoły rok do roku;
- duża elastyczność w wyborze tego, co wyświetlamy na mapie i w rankingu;
- ostrzeżenie przed mało wiarygodnymi wynikami (bo szkoła ma mało danych
  albo wyniki mocno skaczą);
- zero cookies, zero reklam, zero bannera zgód.

## 2. Stan wyjściowy — twarde fakty

Zrobione:

- strona działa i jest kompletna funkcjonalnie (mapa, ranking, strona „O serwisie"
  dwujęzyczna PL/EN);
- jednorazowe posty: grupa rodziców (Google), LinkedIn, grupa FB porównywania
  szkół w Warszawie (sierpień 2026);
- klucz API do podkładu mapowego (CARTO) skonfigurowany.

Braki — i to one definiują ten plan:

- **Zero indeksacji w Google.** Zapytanie `site:herbakamil.github.io/...`
  zwracało 0 wyników (weryfikacja 10.09.2026). Google nigdy strony nie znalazł.
- **Treść niewidoczna w surowym HTML.** Mapa i ranking renderują się
  JavaScriptem z JSON-a: surowy HTML strony głównej to 6 KB bez ani jednej
  nazwy szkoły. Robot, który nie uruchamia JavaScriptu, nie znajdzie ciągu
  „SP 114 Warszawa" w żadnym pliku HTML.
  **Korekta 4.12.2026:** Google JavaScript uruchamia. Test opublikowanego
  adresu `ranking.html` w Search Console pokazał w wyrenderowanym HTML-u
  wiersze rankingu z nazwami szkół, adresami i wynikami (ranking rysuje
  wszystkie szkoły naraz, bez stronicowania). Czyli nazwy szkół są dla Google
  osiągalne — ale wszystkie na jednej stronie, której tytuł i opis nie mówią
  o żadnej konkretnej szkole ani miejscowości. Czy Google faktycznie
  zindeksuje tę treść i pokaże ją na zapytania o pojedynczą szkołę, okaże się
  dopiero po indeksacji (do sprawdzenia w Fazie 6).
- Brak: własnej domeny, tagów Open Graph (link na FB/LinkedIn renderuje się
  bez opisu i miniatury), `meta description`, `sitemap.xml`, `robots.txt`
  (na GitHub Pages w podkatalogu i tak niemożliwy — wymaga własnej domeny),
  Google Search Console, jakiejkolwiek analityki.
- Zero linków zewnętrznych prowadzących do strony (poza postami w zamkniętych
  grupach, których Google nie widzi).

Ograniczenia hostingu (niewiążące): limit 100 GB/mies. transferu ≈ 64 tys.
świeżych wizyt/mies. (1,58 MB gzip na pierwszą wizytę; powracający dostają
HTTP 304 i ~0 B, bo dane zmieniają się raz w roku).

## 3. Konkurencja (stan: listopad 2026)

Opis ten sam, co w sekcji „Podobne serwisy" na stronie „O serwisie" — tam jest jego
źródło:

- [szkolynamapie.pl](https://szkolynamapie.pl/)
  - mapa pokazująca dokładną lokalizację szkół, z oznaczonymi rejonami szkół
    publicznych — w 21 miastach (z województwa mazowieckiego: Warszawa
    i Radom);
  - linki do stron poszczególnych szkół i podstrony dla każdej szkoły z dużą
    ilością informacji o niej;
  - są też podstrony dla poszczególnych miast.
- [rankingedukacji.pl](https://www.rankingedukacji.pl/rankingi/szkoly-podstawowe/warszawa)
  - rankingi szkół podstawowych i liceów;
  - ranking liczony z wyników jednego, ostatniego roku (średnia z 3 ostatnich
    lat tylko wtedy, gdy szkole brakuje wyniku z danego roku);
  - uwzględnia wyniki w olimpiadach;
  - dość dokładne informacje na temat szkół.
- [waszaedukacja.pl](https://waszaedukacja.pl/)
  - ranking podstawówek i liceów w całej Polsce;
  - wiele szkół (nawet topowych) nie ma swoich podstron — brakuje o nich
    informacji;
  - ranking liczony z jednego roku: po 28% za język polski, matematykę
    i język obcy oraz 16% za olimpiady (wagi są podane pod tabelą rankingu);
  - mapa szkół jest na stronach rankingów miast, ukryta pod przyciskiem
    „Pokaż mapę szkół".
- [mapa.wyniki.edu.pl](https://mapa.wyniki.edu.pl/MapaEgzaminow/)
  - mapa ogólnopolska — niestety nie pokazuje lokalizacji na mapie; na
    poziomie Warszawy mamy tylko tabelki dla dzielnic, bez lokalizacji szkół;
  - brakuje metryki łączącej wszystkie przedmioty;
  - nie ma metryki łączącej wszystkie lata.

Wniosek pozycjonerski: frazy ogólne („ranking szkół podstawowych warszawa")
są zajęte przez graczy z historią domeny. Realny teren to **długi ogon**:
zapytania o konkretne gminy i konkretne szkoły — patrz Faza 4.

## 4. Plan

### Faza 1 — domena (warunkuje prawie wszystko dalej)

- [x] wybór nazwy: **`szkolypodstawowemazowieckie.pl`** (wolna w rejestrze
      NASK wg WHOIS z 26.11.2026). **Warunki twarde (decyzja właściciela):
      w nazwie musi być i typ szkół („podstawowe"), i region** — serwis
      obejmuje wyłącznie szkoły podstawowe z województwa mazowieckiego,
      a nazwa szersza od zakresu byłaby oszustwem; ewentualny szerszy serwis
      za lata dostanie własną domenę, a ta będzie przekierowywać.
      Rozważone alternatywy: `mazowieckieszkolypodstawowe.pl` (to samo
      w odwrotnym szyku, ta sama długość — bez przewagi),
      `szkolypodstawowe.mazowsze.pl` (domena regionalna NASK: czytelniejsza
      dzięki kropce i tańsza, ale „Mazowsze" to region historyczny, nie
      województwo, a adres wygląda jak poddomena oficjalnego serwisu
      regionu), warianty krótsze bez „podstawowe" (`szkolymazowieckie.pl`
      i podobne — nie spełniają warunku) oraz rodzina „na mapie"
      (`szkolynamapie.pl` to od jesieni żywy konkurent, podobna nazwa
      wyglądałaby jak podszywanie się).
- [x] rejestrator: **OVHcloud**, domena zarejestrowana 26.11.2026. Wybrany
      za cenę odnowienia (72,56 zł brutto/rok wg cennika z tego dnia) oraz
      darmowy pakiet z jedną skrzynką e-mail i edytorem strefy DNS. Kilku
      rejestratorów ma odnowienie tańsze o 2–10 zł rocznie (Hostido,
      Viperhost, VH.pl), ale bez potwierdzonej obsługi poczty przy samej
      domenie.
- [x] rekordy DNS (ustawione 26.11.2026 w strefie OVH): 4×A
      (185.199.108–111.153) + 4×AAAA (2606:50c0:8000–8003::153) na samej
      domenie, `www CNAME herbakamil.github.io.`; rekordy pocztowe OVH
      (MX, SPF, DKIM) zostawione bez zmian.
- [x] plik `CNAME` w `docs/`.
- [x] GitHub Pages: domena ustawiona, certyfikat wydany, **Enforce HTTPS**
      włączone (sprawdzone 27.11.2026: `http://` i oba warianty z `www`
      przekierowują na `https://szkolypodstawowemazowieckie.pl/`).
- [x] klucz CARTO: zostaje bez zmian (decyzja 27.11.2026). Klucz nie ma
      włączonego ograniczenia („The key works from anywhere"), więc mapa
      działa pod nową domeną. Strony zapisanej przy kluczu
      (`herbakamil.github.io`) nie da się zmienić bez utworzenia nowego
      klucza; wrócić do tematu, gdyby pojawił się znak wodny. Ograniczenia
      nie włączamy — lokalny podgląd na localhost dostałby znak wodny.
- [x] test: stary adres github.io przekierowuje na nową domenę, razem ze
      ścieżkami podstron (sprawdzone 27.11.2026).

### Faza 2 — techniczne SEO (jeden pakiet zmian po domenie)

- [x] tagi Open Graph (`og:title/description/image/url`) na 3 stronach +
      obrazek 1200×630 w repo — naprawia wygląd linka na FB/LinkedIn/WhatsApp;
      UWAGA: już opublikowane posty nie odświeżą karty (LinkedIn zamraża ją
      w chwili publikacji) — działa dla wszystkich przyszłych udostępnień.
      Zrobione 4.12.2026: obrazek `docs/og-image.png` rysuje skrypt
      `scripts/make_og_image.py` z danych mapy (punkt = szkoła, kolory jak na
      mapie), więc po corocznym odświeżeniu danych wystarczy go uruchomić.
- [x] `meta description` per strona (to jest opis w wynikach Google).
      Teksty celowo bez dokładnych liczb i zakresu lat („ponad 1700 szkół",
      „od 2021 roku"), żeby nie zestarzały się po odświeżeniu danych.
- [x] `rel=canonical` per strona (mapa: adres bez `index.html`; stare
      `help.html` i `methodology.html` wskazują na `about.html`).
- [x] `robots.txt` (z własną domeną wreszcie w korzeniu, więc działający)
      + `sitemap.xml` z adresami bezwzględnymi (3 strony).
- [x] tytuł strony „O serwisie" rozszerzony o „mapa i ranking szkół
      podstawowych" — to jedyna dziś strona z tekstem w surowym HTML
      (czytelnym bez uruchamiania JavaScriptu), a stary tytuł („O serwisie —
      Mazowieckie") nie mówił, czego dotyczy.
- [x] Google Search Console: property typu **Domain**, weryfikacja rekordem
      TXT w DNS; zgłosić sitemap; „Request indexing" dla 3 stron.
      Zrobione 4.12.2026: usługa typu Domena zweryfikowana (rekord TXT
      w strefie OVH), mapa witryny zgłoszona i odczytana (3 strony), prośba
      o zindeksowanie wysłana dla trzech adresów. Od tej daty liczymy
      4–6 tygodni do przeglądu z Fazy 6.
- [x] pole About → Website w repo GitHub — ustawione 5.12.2026 na
      `https://szkolypodstawowemazowieckie.pl/`, razem z opisem repo (EN)
      i tematami (topics).

### Faza 3 — pomiar, e-mail, prywatność

- [x] analityka bez cookies: **GoatCounter** — da odsłony, źródła wejść,
      przeglądarki/systemy, szerokości ekranów i kampanie (linki ze znacznikiem
      `utm_source` / `utm_campaign` — przyda się w Fazie 5, bo WhatsApp
      i komunikatory nie przekazują strony odsyłającej).
      Świadomie nie GA4: wymaga zgód i karmi Google danymi odwiedzających.
      Sprawdzone w dokumentacji GoatCountera 5.12.2026 (korekty wcześniejszej
      wersji tego punktu):
      - cena: darmowy przy „rozsądnym publicznym użyciu", także dla małych
        firm (nie tylko „dla niekomercyjnych");
      - lokalizacja: domyślnie na poziomie **kraju**; region (dla Polski
        spodziewane województwo) tylko dla krajów dopisanych do listy
        w ustawieniach „Data collection" (domyślnie US, RU, CN — Polski tam
        nie ma). Miast i miejscowości nie będzie w żadnym wariancie.
        11.12.2026: na liście jest samo `PL`, więc region dla Polski jest
        zbierany (do sprawdzenia w panelu, czy to faktycznie województwa);
      - języki przeglądarek i pojedyncze odsłony („Individual pageviews") są
        domyślnie wyłączone;
      - banner zgód: GoatCounter sam pisze, że zgoda „prawdopodobnie" nie jest
        wymagana, i zastrzega, że to nie porada prawna; cookies nie używa.

      Włączone 11.12.2026: konto `szkolypodstawowemazowieckie` (panel:
      https://szkolypodstawowemazowieckie.goatcounter.com), kod w
      `docs/stats.js`, wpięty w 3 strony. Do GoatCountera trafia tylko ścieżka
      strony, strona odsyłająca, tytuł, szerokość ekranu i znacznik kampanii —
      bez wybranej szkoły i wpisanej frazy. Własne wizyty wyłącza się raz na
      przeglądarkę, otwierając stronę z dopiskiem `#toggle-goatcounter`.
      Do potwierdzenia po wypchnięciu: pierwsze odsłony w panelu.
- [x] `kontakt@szkolypodstawowemazowieckie.pl` — skrzynka z darmowego
      hostingu OVH wziętego razem z domeną (decyzja 26.11.2026; zamiast
      samego przekierowania u rejestratora lub Cloudflare Email Routing).
      Dwa kroki w panelu OVH: (1) „Create an email address" — skrzynka daje
      login do serwera SMTP OVH, potrzebny do wysyłki z Gmaila przez „Wyślij
      jako"; (2) przekierowanie tej skrzynki na prywatny Gmail z zaznaczonym
      „Keep a local copy" — odbiór. Przekierowanie zamiast pobierania poczty
      przez Gmaila, bo Google wycofuje „Sprawdzaj pocztę z innych kont" (POP)
      i sam zaleca przekierowanie po stronie dostawcy.
      Zrobione 11.12.2026: skrzynka działa, adres jest w nowej sekcji
      „Kontakt" na stronie „O serwisie" (PL + EN).
- [x] krótka sekcja „Prywatność" na stronie „O serwisie": zero cookies, co widzi
      statystyka, jakie zasoby ładują się z zewnątrz (kafelki mapy = CARTO
      widzi IP jak każdy serwer). To atut do powiedzenia wprost, nie obowiązek.
      Zrobione 11.12.2026 (PL + EN), opublikowane razem z włączeniem
      statystyk.

### Faza 4 — treść, którą Google ma co indeksować (największa dźwignia)

Do 15.12.2026 strona nie miała żadnej treści statycznej do dopasowania zapytań.
Plan:

- [x] **strony gminne** (~216 gmin z ≥3 szkołami; tytuł nazwą miejscowości,
      np. „Szkoły podstawowe Pruszków — wyniki egzaminu ósmoklasisty").
      Na stronie: średnia gminy na tle województwa (unikalna treść!), statyczna
      tabela szkół z wynikami, linki do mapy/rankingu przefiltrowanych
      (`?q=Pruszków` już działa), linki do sąsiednich gmin. Generowane
      z istniejącego JSON-a przy eksporcie.
      Zrobione 15.12.2026: **217 stron i spis według powiatów** pod `/gminy/`
      (np. `/gminy/pruszkow.html`), obejmują 1604 z 1743 szkół; 84 gminy
      z 1–2 szkołami strony nie mają. Poza planem doszły: mała mapa szkół
      gminy z linkiem otwierającym pełną mapę w tym miejscu, kolejność szkół
      rok po roku oraz pozycja „Gminy" w górnym pasku. Zamiast „sąsiednich
      gmin" są linki do pozostałych gmin powiatu (danych o sąsiedztwie nie
      mamy). Strony i `sitemap.xml` pisze jedno polecenie,
      `scripts/make_static_pages.py`, uruchamiane po każdym eksporcie danych.
      Miasto i gmina wiejska o tej samej nazwie w jednym powiecie (13 stron,
      np. Garwolin, Mińsk Mazowiecki) zostają **celowo na jednej stronie**:
      rodzic porównuje szkoły z okolicy, nie jednostki administracyjnej.
      Taka strona nazywa obie gminy, przy każdej szkole podaje, do której
      należy, i pokazuje osobne średnie dla miasta i gminy wiejskiej (eksport
      zawiera typ gminy od 15.12.2026). Tego samego dnia pisownia powiatów
      i gmin została ujednolicona u źródła, w notebooku (plik z 2021 r.
      zapisywał powiaty małą literą).
      Mapa witryny miała wtedy 221 adresów, po dodaniu dzielnic Warszawy 239,
      a po dodaniu stron szkół ma 1982 (Google sam ją odczyta ponownie; można
      też zgłosić ją jeszcze raz).
- [x] **strony per szkoła** (1743) — długi ogon „SP 114 Warszawa wyniki";
      prawie pusta konkurencja na te frazy. Druga iteracja, po gminnych
      (ta sama maszyneria szablonowa). Bonus: wizyta z Google na stronę
      szkoły to ~10 KB zamiast 1,58 MB.
      Zrobione 15.12.2026: **1743 strony** pod `/szkoly/<rspo>.html` (np.
      `/szkoly/48848.html`), mediana 13 KB. Na stronie: wyniki z trzech
      przedmiotów z klasą przy każdym, na tle dzielnicy lub gminy
      i województwa; miejsce w województwie, gminie i dzielnicy; pięć
      najbliższych szkół na małej mapie i w tabeli; wyniki rok po roku.
      Nazwy szkół są zapisane zwykłą pisownią zamiast wersalików OKE. Mapa
      (dymek szkoły) i ranking (szczegóły szkoły) mają link „Strona szkoły".
      Wszystkie strony są w mapie witryny.
- [x] statyczny indeks wszystkich szkół (ścieżka odkrycia dla robota).
      Spis gmin już jest (`/gminy/`); indeks szkół ma sens razem ze stronami
      szkół.
      Zrobione 15.12.2026 bez osobnej strony: na stronach gmin i dzielnic
      nazwa każdej szkoły prowadzi do jej strony, a spis gmin kończy się
      sekcją „Gminy z jedną lub dwiema szkołami" ze 139 szkołami, które nie
      mają strony gminnej. Do każdej z 1743 stron prowadzi zwykły link.
- [x] znane ograniczenie: **Warszawa = 377 szkół (22%) bez dzielnicy** w danych
      OKE, więc frazy „szkoły podstawowe mokotów" poza zasięgiem; opcja:
      przypisanie dzielnic point-in-polygon z granic m.st. (mamy współrzędne
      szkół; granice dzielnic to otwarte dane).
      Zrobione 15.12.2026, prościej niż w planie: dzielnicę podaje Nominatim
      dla położenia szkoły, bez plików granic. 375 z 377 warszawskich szkół ma
      dzielnicę (2 bez ustalonego położenia jej nie mają). Powstało **18 stron
      dzielnic** (np. `/gminy/warszawa-ursynow.html`) w szablonie stron
      gminnych, z porównaniem dzielnicy do całej Warszawy; strona Warszawy ma
      tabelę dzielnic. Ranking wyszukuje po dzielnicy, a mapa i ranking linkują
      do strony dzielnicy. Razem jest teraz 236 stron pod `/gminy/`, a mapa
      witryny ma 239 adresów.
- [x] błędne położenie części szkół (wykryte 15.12.2026 dzięki mapom na
      stronach gmin): geokoder brał inną wieś o tej samej nazwie. Audyt
      wszystkich 1731 położeń znalazł 63 szkoły poza własną gminą lub powiatem
      (mediana 69 km od właściwego miejsca). 60 ma nowe, zweryfikowane
      położenie, 1 zachowała dotychczasowe, 2 zniknęły z mapy (zostają
      w rankingu). Geokoder podaje teraz powiat w zapytaniu i przyjmuje tylko
      wynik leżący we właściwej gminie i powiecie.
- [ ] ryzyko do pilnowania: setki generowanych stron = wzorzec „doorway pages";
      obrona: każda strona niesie realne, unikalne dane (6 lat × 3 przedmioty
      × wynik/miejsce/percentyl), nie zajawkę.

### Faza 5 — dystrybucja

- [ ] **kalendarz jest strategią**: rekrutacja do klas I trwa ~luty–kwiecień;
      wtedy popyt jest pilny, dziś żaden. Strony i indeksacja muszą dojrzeć
      do ~stycznia, posty powtórzyć w sezonie.
- [ ] **linki zewnętrzne** — dla świeżej domeny ważą więcej niż całe on-page
      SEO razem wzięte. Pomysły do oceny: lokalne media (z wyraźnym linkiem
      do sekcji „Co nie jest celem" — ryzyko przeinaczenia w „ranking
      najlepszych"!), blogi rodzicielskie/edukacyjne, społeczności open data
      (jawny pipeline to dla nich treść sama w sobie), zestawienia narzędzi.
- [ ] powtórka w grupach rodzicielskich (dzielnicowe grupy „rekrutacja /
      przyszli pierwszoklasiści") — luty.
- [ ] rozważyć notkę prasową z gotowym akapitem metodycznym.

### Faza 6 — pętla zwrotna

- [ ] przegląd Search Console po 4–6 tygodniach od indeksacji (wyświetlenia,
      frazy) — wcześniej dane nic nie powiedzą; świeża domena bez linków
      nie pozycjonuje się w tydzień.
- [ ] decyzja o drugiej iteracji treści na podstawie fraz, które realnie
      przynoszą wyświetlenia.

## 5. Pytania do Ciebie (osoby od SEO/marketingu)

Nazwa domeny jest już rozstrzygnięta (patrz Faza 1) — nie jest pytaniem.

1. **Gminy czy szkoły najpierw?** Nasz argument za gminami: 216 stron zamiast
   1743, bogatsza pojedyncza strona; za szkołami: niemal zerowa konkurencja
   w długim ogonie.
2. **Źródła linków** — konkretne tytuły/serwisy/ludzie, do których warto
   zapukać w naszym temacie?
3. Czy widzisz ryzyka (doorway, kanibalizacja fraz między gminą a szkołą),
   których nie uwzględniliśmy?
4. Czego brakuje w tym planie?
