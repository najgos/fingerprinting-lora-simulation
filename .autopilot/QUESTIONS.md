# Do zatwierdzenia: warunki etapu 2 (kontrakt 7, szkic w `.autopilot/contract/PLAN.md`, "Stage 2")

## Wynik etapu 1
Etap 1 jest skończony: przeszło 15 z 15 warunków, druga ocena też jest pozytywna. Działają: wspólny cykl czterech nadajników, odczyt planu skanu, skan punkt po punkcie z zapisem i dokończeniem po zaniku prądu. Wszystko sprawdzono na komputerze, z udawanym radiem i udawaną pamięcią; na płytce nic nie było jeszcze próbowane.

- Biblioteka plików littlefs miała błąd, przez który zapis jednego pliku mógł po cichu nadpisać inny. Projekt ma własną kopię tej biblioteki z jedną poprawką.
- Czas, na który według odbiornika starczy pamięci, bywa minimalnie za długi, gdy pamięć jest prawie pełna. Pomiary na tym nie cierpią.
- Plik skanu zapisany ponownie w edytorze, który zmienia końce linii (np. w Notatniku), odbiornik uzna za obcy.

## Co powstanie w etapie 2
Przejścia z odbiornikiem: z pozycją na żywo oraz przejścia odświeżające, które poprawiają mapę. Nadal na komputerze.

1. Mapa i trasy: odczytane tak, jak zapisuje je program; uszkodzone lub z innego miejsca są odrzucane z podaniem powodu.
2. Pozycja na żywo: zgodna z przykładem z opisu, a przy tych samych liczbach losowych zgodna z programem do 1 cm.
3. Całe przejścia: średni błąd pozycji najwyżej 0,3 m większy niż w programie.
4. Zapis przejścia: każda ramka, naciśnięcie, cofnięcie i pozycja; program czyta plik bez uwag.
5. Radio i przyciski działają także wtedy, gdy odbiornik liczy pozycję albo kasuje pamięć.
6. Zanik prądu w dowolnej chwili: przejście jest całe do tego miejsca, inne pliki są nietknięte.
7. Koniec przejścia: przyciskiem, przy pełnej pamięci i po 24 godzinach. Przed startem odbiornik podaje, na jak długo starczy pamięci.
8. Pamięć z plikami z etapów 0 i 1 nadal się otwiera.

Do wiedzy:
- Oba rodzaje przejść mają wspólną numerację plików: walk-001.csv, walk-002.csv itd.
- Dziewięć wolnych sprawdzeń (osiem z etapów 0 i 1, jedno z etapu 2) nie rusza przy każdej poprawce, tylko przy zamknięciu etapu i gdy zmiana ich dotyczy.

## Pytania na później
- Przed etapem 3: co dokładnie pokazuje ekran. Tam też wchodzi ostrzeżenie o słabej baterii (3,5 V).
- Przed etapem 4: szczegóły modułu radiowego i wersja RadioLib.
- Przed etapem 5: zmiany w README i opisie plików.

## Pytanie
Czy zatwierdzasz te warunki etapu 2, żeby można było zacząć go budować? (Propozycja: tak.)
