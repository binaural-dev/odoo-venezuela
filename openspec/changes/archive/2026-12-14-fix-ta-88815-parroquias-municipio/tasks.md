## 1. Datos

- [x] 1.1 Reubicar las parroquias 652-655 en Trujillo, 651 en Sucre (Trujillo) y 673-677 en
  Libertador, y corregir los
  nombres de las parroquias 20 y 677 (`l10n_ve_location/data/res_country_parish_data.xml`)
- [x] 1.2 Subir la versión a 19.0.1.3.1 (`l10n_ve_location/__manifest__.py`)

## 2. Migración

- [x] 2.1 Pre-migración que alinea el municipio y el estado del contacto con los de su
  parroquia reubicada, y cuenta en el log las ciudades de otro estado
  (`l10n_ve_location/migrations/19.0.1.3.1/pre-migration.py`)

## 3. Pruebas

- [x] 3.1 Datos maestros: Libertador con sus 22 parroquias, 651-655 fuera (651 en Sucre,
  Trujillo), 673-677 dentro,
  «Leoncio Martínez» y «23 de Enero»
  (`l10n_ve_location/tests/test_res_country_parish_data.py`)
- [x] 3.2 Migración: contacto con el municipio anterior, con otro municipio, ya correcto y
  repetición; la ciudad decide: sin ciudad o ciudad del estado nuevo se alinean municipio y
  estado, ciudad del estado anterior o de otro estado no se toca y se informa en el log
  (incluido el caso de Caracas con «Matriz»); estado corregido a mano se respeta
  (`l10n_ve_location/tests/test_res_country_parish_data.py`)
