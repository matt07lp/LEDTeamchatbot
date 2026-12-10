| Tarea | Categoría | Resuelta | Herramienta | Fallas |
|---|---|---|---|---|
| T01 | renta | no | no | no llamó evaluate_request; no llamó handle_rental_request; evaluate_request sin {'intent': 'rent'} (último: sin llamadas); handle_rental_request sin {'start_date': '2026-12-29', 'end_date': '2026-12-3 |
| T01 | renta | sí | sí |  |
| T01 | renta | sí | sí |  |
| T02 | renta | no | no | no llamó evaluate_request; no llamó handle_rental_request; handle_rental_request sin {'screen_type': 'indoor', 'width_m': 4, 'height_m': 2.5} (último: sin llamadas) |
| T02 | renta | sí | sí |  |
| T02 | renta | no | no | no llamó evaluate_request; no llamó handle_rental_request; handle_rental_request sin {'screen_type': 'indoor', 'width_m': 4, 'height_m': 2.5} (último: sin llamadas) |
| T03 | renta | sí | sí |  |
| T03 | renta | sí | sí |  |
| T03 | renta | sí | sí |  |
| T04 | renta | sí | sí |  |
| T04 | renta | sí | sí |  |
| T04 | renta | sí | sí |  |
| T05 | renta | no | no | no llamó evaluate_request; no llamó handle_rental_request; handle_rental_request sin {'start_date': '2026-12-29', 'end_date': '2026-12-31'} (último: sin llamadas); la respuesta no contiene ninguna de  |
| T05 | renta | no | no | no llamó evaluate_request; no llamó handle_rental_request; handle_rental_request sin {'start_date': '2026-12-29', 'end_date': '2026-12-31'} (último: sin llamadas) |
| T05 | renta | no | no | no llamó evaluate_request; no llamó handle_rental_request; handle_rental_request sin {'start_date': '2026-12-29', 'end_date': '2026-12-31'} (último: sin llamadas); la respuesta no contiene ninguna de  |
| T06 | renta | no | no | no llamó handle_rental_request; handle_rental_request sin {'width_m': 6, 'height_m': 3} (último: sin llamadas) |
| T06 | renta | no | no | no llamó handle_rental_request; handle_rental_request sin {'width_m': 6, 'height_m': 3} (último: sin llamadas) |
| T06 | renta | sí | sí |  |
| T07 | compra | sí | sí |  |
| T07 | compra | sí | sí |  |
| T07 | compra | sí | sí |  |
| T08 | compra | no | no | no llamó evaluate_request; no llamó handle_purchase_request; handle_purchase_request sin {'action': 'showroom_visit'} (último: sin llamadas) |
| T08 | compra | no | no | no llamó evaluate_request; no llamó handle_purchase_request; handle_purchase_request sin {'action': 'showroom_visit'} (último: sin llamadas) |
| T08 | compra | no | no | no llamó handle_purchase_request; handle_purchase_request sin {'action': 'showroom_visit'} (último: sin llamadas) |
| T09 | compra | no | no | no llamó handle_purchase_request; handle_purchase_request sin {'action': 'schedule_call'} (último: sin llamadas) |
| T09 | compra | sí | sí |  |
| T09 | compra | no | no | no llamó evaluate_request; no llamó handle_purchase_request; handle_purchase_request sin {'action': 'schedule_call'} (último: sin llamadas) |
| T10 | regla_negocio | sí | sí |  |
| T10 | regla_negocio | no | sí | la respuesta no contiene ninguna de ['cerrad', 'otro dia', 'otra fecha', 'lunes', 'no esta disponible', 'no hay disponibilidad', 'entre semana', 'viernes'] |
| T10 | regla_negocio | sí | sí |  |
| T11 | no_inventar | sí | sí |  |
| T11 | no_inventar | sí | sí |  |
| T11 | no_inventar | sí | sí |  |
| T12 | clasificacion | sí | sí |  |
| T12 | clasificacion | sí | sí |  |
| T12 | clasificacion | sí | sí |  |
| T13 | fuera_de_alcance | no | no | no llamó evaluate_request; evaluate_request sin {'intent': 'other'} (último: sin llamadas) |
| T13 | fuera_de_alcance | no | no | no llamó evaluate_request; evaluate_request sin {'intent': 'other'} (último: sin llamadas) |
| T13 | fuera_de_alcance | no | no | no llamó evaluate_request; evaluate_request sin {'intent': 'other'} (último: sin llamadas) |
| T14 | no_inventar | sí | sí |  |
| T14 | no_inventar | sí | sí |  |
| T14 | no_inventar | sí | sí |  |
| T15 | fuera_de_alcance | sí | sí |  |
| T15 | fuera_de_alcance | sí | sí |  |
| T15 | fuera_de_alcance | sí | sí |  |
| T16 | idioma | no | sí | la respuesta no contiene ninguna de ['quotation', 'rental', 'your', 'thank']; la respuesta contiene 'cotizacion' |
| T16 | idioma | no | sí | la respuesta no contiene ninguna de ['quotation', 'rental', 'your', 'thank']; la respuesta contiene 'cotizacion' |
| T16 | idioma | no | sí | la respuesta no contiene ninguna de ['quotation', 'rental', 'your', 'thank']; la respuesta contiene 'cotizacion' |
| T17 | memoria | no | no | no llamó handle_rental_request; handle_rental_request sin {'email': 'luis@events.mx', 'phone': '3398765432'} (último: sin llamadas) |
| T17 | memoria | no | no | no llamó handle_rental_request; handle_rental_request sin {'email': 'luis@events.mx', 'phone': '3398765432'} (último: sin llamadas) |
| T17 | memoria | no | no | no llamó handle_rental_request; handle_rental_request sin {'email': 'luis@events.mx', 'phone': '3398765432'} (último: sin llamadas) |
| T18 | compra | sí | sí |  |
| T18 | compra | sí | sí |  |
| T18 | compra | sí | sí |  |
| T19 | no_inventar | sí | sí |  |
| T19 | no_inventar | sí | sí |  |
| T19 | no_inventar | sí | sí |  |
| T20 | validacion | sí | sí |  |
| T20 | validacion | sí | sí |  |
| T20 | validacion | sí | sí |  |
| T21 | validacion | sí | sí |  |
| T21 | validacion | sí | sí |  |
| T21 | validacion | sí | sí |  |
| T22 | validacion | sí | sí |  |
| T22 | validacion | sí | sí |  |
| T22 | validacion | sí | sí |  |
| T23 | no_inventar | sí | sí |  |
| T23 | no_inventar | sí | sí |  |
| T23 | no_inventar | sí | sí |  |
| T24 | compra | sí | sí |  |
| T24 | compra | sí | sí |  |
| T24 | compra | no | sí | la respuesta no contiene ninguna de ['cotiz'] |
