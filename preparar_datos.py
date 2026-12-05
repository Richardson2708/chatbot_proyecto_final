"""Prepara los datos del notebook y, bajo solicitud, entrena ResNet50."""
import argparse
from pathlib import Path

from bot_kpis import _extraer_zip_seguro, buscar_documento, entrenar_resnet50_ttn


def main():
    """Extrae los insumos del proyecto y, cuando se solicita, entrena el modelo visual."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip", type=Path, help="documentos.zip del paquete Colab")
    parser.add_argument("--destino", type=Path, default=Path("datos"))
    parser.add_argument("--entrenar", action="store_true", help="Genera resnet50_ttn.pth")
    args = parser.parse_args()

    raiz = _extraer_zip_seguro(args.zip, args.destino / "documentos")
    for nombre in ("Calculo_KPIs.csv", "bitacora.zip", "frases_intenciones.csv"):
        buscar_documento(nombre, raiz)
    _extraer_zip_seguro(buscar_documento("bitacora.zip", raiz), args.destino / "bitacora_extraida")
    if args.entrenar:
        dataset = _extraer_zip_seguro(
            buscar_documento("dataset_ttn.zip", raiz), args.destino / "dataset_ttn_extraido"
        )
        entrenar_resnet50_ttn(dataset, epocas=5)


if __name__ == "__main__":
    main()

