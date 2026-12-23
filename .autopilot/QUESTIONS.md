# Pytania, runda 1

1. **W jakim języku rozmawiamy?** Polski (zalecane) / angielski
2. **Kod do nadajników i odbiornika jeszcze nie istnieje. Czy ma powstać w tym projekcie?**
   - Tylko program (zalecane): program, dokładny opis plików dla urządzeń i „wirtualne urządzenie” do prób bez sprzętu.
   - Program, potem kod: na końcu dochodzą etapy z kodem ESP32; działanie na płytkach trzeba sprawdzić samodzielnie.
   - Kod razem z programem: urządzenia i program powstają równolegle.
3. **Odbiornik nie ma karty SD, ma USB-C. Jak skany, mapa i spacer mają przechodzić między nim a komputerem?**
   - Jak pendrive (zalecane): po podłączeniu odbiornik widać jako dysk, a program czyta i zapisuje zwykłe pliki.
   - Przycisk w programie: program sam pobiera i wgrywa przez port szeregowy.
   - Wi-Fi: odbiornik wystawia stronę do pobierania i wgrywania plików.
4. **Co odbiornik ma robić podczas spaceru z wgraną mapą?**
   - Pozycja na żywo i zapis (zalecane): liczy i pokazuje pozycję na ekranie, zapisuje też surowe RSSI.
   - Tylko zapis: pozycję liczy dopiero program po spacerze.
