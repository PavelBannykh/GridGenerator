"""Паспорта цепей для штатных профилей. Источники и условия в specs/LineCatalog.md."""

from math import tau

from GridGenerator.model import LinePassport


def _overhead(
    conductor: str,
    phase_count: int,
    r0: float,
    x0: float,
    b_micro: float,
    wire_limit_a: int,
) -> LinePassport:
    construction = "overhead" if phase_count == 1 else "overhead bundled phase"
    return LinePassport(
        conductor,
        construction,
        phase_count,
        r0,
        x0,
        -b_micro * 1e-6,
        phase_count * wire_limit_a / 1000,
    )


def _insulated(
    conductor: str,
    construction: str,
    r0: float,
    x0: float,
    capacitance_nf: float,
    limit_ka: float,
) -> LinePassport:
    return LinePassport(conductor, construction, 1, r0, x0, -tau * 50 * capacitance_nf * 1e-9, limit_ka)


OVERHEAD_110_KV = (
    _overhead("АС-70", 1, 0.422, 0.444, 2.547, 265),
    _overhead("АС-95", 1, 0.301, 0.434, 2.611, 330),
    _overhead("АС-120", 1, 0.249, 0.427, 2.658, 390),
    _overhead("АС-150", 1, 0.204, 0.420, 2.707, 450),
    _overhead("АС-185", 1, 0.159, 0.413, 2.747, 510),
    _overhead("АС-240", 1, 0.118, 0.405, 2.808, 610),
)

OVERHEAD_220_KV = (
    _overhead("АС-240", 1, 0.118, 0.435, 2.604, 610),
    _overhead("АС-300", 1, 0.096, 0.429, 2.645, 710),
    _overhead("АС-400", 1, 0.073, 0.420, 2.701, 825),
    _overhead("АС-500", 1, 0.059, 0.413, 2.740, 960),
)

OVERHEAD_330_KV = (
    _overhead("АС-240", 2, 0.059, 0.331, 3.790, 605),
    _overhead("АС-300", 2, 0.048, 0.328, 3.410, 690),
    _overhead("АС-400", 2, 0.0365, 0.323, 3.460, 830),
    _overhead("АС-500", 2, 0.0295, 0.320, 3.497, 960),
)

OVERHEAD_500_KV = (
    _overhead("АС-300", 3, 0.033, 0.310, 3.970, 690),
    _overhead("АС-330", 3, 0.029, 0.308, 3.604, 730),
    _overhead("АС-400", 3, 0.0243, 0.306, 3.623, 825),
    _overhead("АС-500", 3, 0.0197, 0.304, 3.645, 945),
)

OVERHEAD_750_KV = (_overhead("АС-300/48", 5, 0.020, 0.288, 4.11, 690),)

# Приведённый справочник ВЛ 10 кВ не задаёт зарядную проводимость.
OVERHEAD_10_KV = (
    _overhead("А-25", 1, 1.150, 0.402, 0.0, 135),
    _overhead("А-50", 1, 0.578, 0.380, 0.0, 215),
    _overhead("АС-70/11", 1, 0.422, 0.367, 0.0, 265),
    _overhead("АС-95/16", 1, 0.301, 0.356, 0.0, 330),
    _overhead("А-120", 1, 0.246, 0.349, 0.0, 375),
)

CABLE_10_KV = (
    _insulated("NA2XS2Y 1x70 RM/25 6/10 kV", "underground XLPE single-core", 0.443, 0.123, 280, 0.217),
    _insulated("NA2XS2Y 1x95 RM/25 6/10 kV", "underground XLPE single-core", 0.313, 0.123, 315, 0.249),
    _insulated("NA2XS2Y 1x150 RM/25 6/10 kV", "underground XLPE single-core", 0.206, 0.110, 360, 0.315),
    _insulated("NA2XS2Y 1x240 RM/25 6/10 kV", "underground XLPE single-core", 0.122, 0.105, 456, 0.416),
)

CABLE_04_KV = (
    _insulated("NAYY 4x50 SE", "underground PVC four-core", 0.642, 0.083, 210, 0.142),
    _insulated("NAYY 4x120 SE", "underground PVC four-core", 0.225, 0.080, 264, 0.242),
    _insulated("NAYY 4x150 SE", "underground PVC four-core", 0.208, 0.080, 261, 0.270),
)

AERIAL_04_KV = (
    _insulated("704CLOBAC", "overhead insulated bundled cable", 0.443, 0.0893, 0.553, 0.175),
    _insulated("954CLOBAC", "overhead insulated bundled cable", 0.320, 0.0868, 0.566, 0.215),
    _insulated("1204CLOBAC", "overhead insulated bundled cable", 0.253, 0.0844, 0.631, 0.250),
)
