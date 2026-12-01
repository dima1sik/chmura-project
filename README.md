# Projekt AWS — zamówienia

Autor: Dmytro Nesvitailo, grupa 2

## Laboratorium 3

- Wariant: zamówienia.
- Region: eu-north-1 (Stockholm).
- Prefiks własnych zasobów: dmytro-nesvitailo.
- Używam własnego bucketu S3.
- Dozwolony prefiks danych: dmytro-nesvitailo/input/.
- Obiekt kontrolny: control/control.txt.
- Rola odczytująca: dmytro-nesvitailo-s3-reader.
- Rola przygotowująca dane: AccountFullAccessRole.

Bucket ma włączone wszystkie cztery ustawienia Block Public Access.
Polityka roli pozwala wyłącznie na s3:GetObject we własnym prefiksie.
Listowanie nie jest potrzebne, ponieważ znam dokładny klucz pliku.

## Wynik

Rola odczytująca pobrała zlecenia.csv. Plik jest zgodny z oryginałem
i zawiera nagłówek oraz 12 rekordów.

Ta sama rola otrzymała AccessDenied dla istniejącego obiektu
control/control.txt w tym samym buckecie. Istnienie obu obiektów
potwierdzono wcześniej rolą przygotowującą dane.

Dowód obu odczytów: dowody/03-iam-s3.txt.
Polityki IAM: iam/trust-policy.json i iam/read-policy.json.

Próbka, bucket, region i prefiks pozostają do kolejnych laboratoriów.

## Nazwa bucketu i anonimizacja

Nazwa bucketu: dmytro-nesvitailo-chmura-<ACCOUNT_ID>.
W dowodzie i politykach XXXXXXXXXXXX zastępuje numer konta AWS.
Przed ponownym wdrożeniem polityk należy zastąpić tę wartość własnym
numerem konta. Zapisane polityki są zanonimizowanymi kopiami konfiguracji.

## HTTP API i DynamoDB (plik zadania lab-04-api-dynamodb.md)

Region: eu-north-1. Prefiks nazw: dmytro-nesvitailo.
apiVersion jest tekstem; obecna wartość: "1.0".
Na tym etapie zapisujemy DRAFT. Decyzje biznesowe i kody reason
zostaną dodane w etapie przetwarzania.

### Wdrożenie w AWS CloudShell

Uruchom z katalogu głównego projektu:
~~~bash
python3 scripts/deploy_lab04.py
python3 scripts/verify_lab04.py
~~~

Pierwszy skrypt uruchamia testy jednostkowe i generuje szablon
CloudFormation z kodu api/handler.py. Tworzy tabelę DynamoDB z kluczem
requestId (String), Lambdę Python 3.12, jej rolę, grupę logów
z retencją 7 dni oraz API Gateway HTTP API.

Rola Lambda ma GetItem i PutItem tylko na tabeli projektu oraz
CreateLogStream i PutLogEvents tylko w swojej grupie logów.
Trasy używają AWS_IAM. Klient musi mieć execute-api:Invoke.
Skrypt verify_lab04.py podpisuje żądania SigV4 danymi sesji CloudShell.
Adres API i nazwy zasobów zapisuje lab04-deployment.json.

POST /requests tworzy DRAFT i zwraca 201, requestId i względny statusUrl.
GET /requests/{id} odczytuje rekord ze spójnością silną i zwraca 200
oraz apiVersion. Nieznane UUID daje 404, błędne dane 400.
Ponowienie z tymi samymi danymi zwraca 200. Zmiana payload lub scenario
daje 409, bez modyfikacji istniejących danych.
Warunek attribute_not_exists(requestId) chroni przed nadpisaniem
przy równoległych żądaniach. Kolejność pól JSON nie wpływa na porównanie.
quantity musi być dodatnią liczbą całkowitą o maksymalnie 38 cyfrach.

Test test_concurrent_posts_create_only_one_record wykrywa błąd
tworzenia duplikatów lub nadpisania podczas równoczesnych żądań.
test_conflict_keeps_previous_data sprawdza zachowanie pierwotnego
rekordu po konflikcie.

Wyniki działającego API zapisuje dowody/04-http-api.txt.
Opcjonalny fragment CloudWatch trafia do dowody/04-cloudwatch.txt.
Weryfikacja w AWS została wykonana 2026-12-01. Wszystkie próby HTTP
zakończyły się oczekiwanymi wynikami. Testy jednostkowe: 8/8 OK.
Zapis dowody/04-http-api.txt pochodzi z rzeczywistych żądań w CloudShell.

DynamoDB używa PAY_PER_REQUEST, API ma limit 5 żądań/s.
Zachowaj tabelę, Lambdę i adres API do kolejnego etapu.

CloudWatch: odnaleziono wpisy create (201), read (200), repeat (200),
conflict (409) oraz ponowny read (200) dla ID z dowodu HTTP.
