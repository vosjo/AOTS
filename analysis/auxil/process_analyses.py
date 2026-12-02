from analysis.categories import category_derived_parameters, parse_derived_parameter_specs
from analysis.services import parameter_io

from . import read_analyses


def _rv_statistics(analmethod, data) -> dict:
    """Measurement statistics (ΔRV, mean RV, log p) of an RV curve."""
    from analysis.auxil.rv_hdf5 import (
        get_measurements_table,
        is_rv_curve_v2,
        rv_measurement_statistics,
    )
    from analysis.categories import AnalysisCategory

    if analmethod.category != AnalysisCategory.RV_CURVE or not is_rv_curve_v2(data):
        return {}
    mtable = get_measurements_table(data)
    return rv_measurement_statistics(mtable) if mtable is not None else {}


def create_parameters(analmethod, data):
    """Adds all parameters from the analfile."""
    from analysis.auxil.parameter_flags import record_flags

    parameters = read_analyses.get_parameters(data)
    parameters.update(_rv_statistics(analmethod, data))
    for name, value in parameters.items():
        if name == 't0':
            name = 't00'

        component = 0
        if name[-1] in ['0', '1', '2']:
            component = int(name[-1])
            name = name[:-1]

        parameter_io.create_measurement(
            star=analmethod.star,
            name=name,
            component=component,
            # get_parameters records are [value, error_l, error_u, unit].
            value=value[0],
            error_l=value[1],
            error_u=value[2],
            unit=value[3],
            fixed=record_flags(value)[0],
            limit=record_flags(value)[1],
            analysis=analmethod,
            run_after=False,
        )

    if analmethod.star_id:
        parameter_io.after_star_parameters_batch(analmethod.star)

    return len(parameters.keys())


def create_derived_parameters(analmethod):
    """Adds category-configured derived parameters for the analysis star."""
    params = category_derived_parameters(analmethod.category)
    if params.strip() == '':
        return 0

    created = 0
    for pname, pcomp in parse_derived_parameter_specs(params):
        if parameter_io.create_derived_record(
            star=analmethod.star,
            project=analmethod.project,
            name=pname,
            component=pcomp,
        ):
            created += 1

    return created


def process_analysis_file(file_id):
    from analysis.services.analysis_ingestion import ingest_analysis_file
    result = ingest_analysis_file(file_id)
    return result.success, result.message
