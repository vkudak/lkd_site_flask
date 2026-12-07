import os
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from flask import current_app, send_file
from flask_login import current_user
from flask_restx import Namespace, Resource

from app.models import Lightcurve, Satellite
from app.sat_utils import lc_to_file


api = Namespace("lightcurves", description="Light curve downloads")


class RSOInputError(ValueError):
    pass


@lru_cache(maxsize=1)
def _load_rso_model(model_path):
    from satellite_lc_ml.inference import load_model_artifact

    return load_model_artifact(model_path)


def _predict_rso_status(lightcurve, model_path):
    from satellite_lc_ml.data import CurveExportError, database_curve_to_prediction_record
    from satellite_lc_ml.inference import predict_record

    try:
        record = database_curve_to_prediction_record(lightcurve)
    except CurveExportError as error:
        raise RSOInputError(str(error)) from error

    return predict_record(record, _load_rso_model(str(model_path)))


def _rso_model_path():
    project_root = Path(current_app.root_path).parent
    configured_path = (
        current_app.config.get("RSO_MODEL_PATH")
        or os.environ.get("RSO_MODEL_PATH")
        or project_root / "artifacts" / "satellite-state-v1" / "model.joblib"
    )
    model_path = Path(configured_path)
    if not model_path.is_absolute():
        model_path = project_root / model_path
    return model_path


def _download_response(lc_id):
    lc = Lightcurve.get_by_id(lc_id)
    if lc is None:
        return {"message": "Light curve not found"}, 404

    file_data, filename = lc_to_file(lc.id)
    return send_file(
        file_data,
        as_attachment=True,
        download_name=filename,
        mimetype="text/csv",
    )


def _satellite_archive(satellite, identifier_name, identifier):
    if satellite is None:
        return {"message": f"Satellite with {identifier_name} {identifier} not found"}, 404

    lightcurves = Lightcurve.query.filter_by(sat_id=satellite.id).order_by(
        Lightcurve.ut_start, Lightcurve.id
    ).all()
    if not lightcurves:
        return {"message": "No light curves found for this satellite"}, 404

    archive_buffer = BytesIO()
    with ZipFile(archive_buffer, "w", ZIP_DEFLATED) as archive:
        for lightcurve in lightcurves:
            file_data, filename = lc_to_file(lightcurve.id)
            archive.writestr(f"{lightcurve.id}_{filename}", file_data.getvalue())

    archive_buffer.seek(0)
    return send_file(
        archive_buffer,
        as_attachment=True,
        download_name=f"lightcurves_{identifier_name}_{identifier}.zip",
        mimetype="application/zip",
    )


@api.route("/<int:lc_id>")
class LightcurveDownload(Resource):
    @api.doc(security="SessionAuth", description="Download one light curve by its database ID")
    @api.response(401, "Authentication required")
    @api.response(404, "Light curve not found")
    def get(self, lc_id):
        if not current_user.is_authenticated:
            return {"message": "Authentication required. Please log in."}, 401
        return _download_response(lc_id)


@api.route("/<int:lc_id>/rso-status")
class LightcurveRSOStatus(Resource):
    @api.doc(
        security="SessionAuth",
        description="Predict the RSO state from one light curve",
    )
    @api.response(200, "RSO state prediction")
    @api.response(401, "Authentication required")
    @api.response(403, "Satellite access is required")
    @api.response(404, "Light curve not found")
    @api.response(422, "Light curve cannot be analyzed")
    @api.response(503, "RSO inference is not configured")
    def get(self, lc_id):
        if not current_user.is_authenticated:
            return {"message": "Authentication required. Please log in."}, 401
        if not current_user.sat_access:
            return {"message": "Satellite access is required."}, 403

        lightcurve = Lightcurve.get_by_id(lc_id)
        if lightcurve is None:
            return {"message": "Light curve not found"}, 404

        model_path = _rso_model_path()
        if not model_path.is_file():
            current_app.logger.error("RSO model artifact not found at %s", model_path)
            return {"message": "RSO status service is not configured."}, 503

        try:
            prediction = _predict_rso_status(lightcurve, model_path)
        except ModuleNotFoundError:
            current_app.logger.exception("RSO inference package is unavailable")
            return {"message": "RSO status service is not configured."}, 503
        except RSOInputError as error:
            return {"message": str(error)}, 422

        return {"lightcurve_id": lightcurve.id, **prediction}, 200


@api.route("/norad/<string:norad>")
class LightcurvesByNorad(Resource):
    @api.doc(security="SessionAuth", description="Download all satellite light curves by NORAD as a ZIP archive")
    @api.response(401, "Authentication required")
    @api.response(404, "Satellite or light curves not found")
    def get(self, norad):
        if not current_user.is_authenticated:
            return {"message": "Authentication required. Please log in."}, 401
        return _satellite_archive(Satellite.get_by_norad(norad), "norad", norad)


@api.route("/cospar/<string:cospar>")
class LightcurvesByCospar(Resource):
    @api.doc(security="SessionAuth", description="Download all satellite light curves by COSPAR as a ZIP archive")
    @api.response(401, "Authentication required")
    @api.response(404, "Satellite or light curves not found")
    def get(self, cospar):
        if not current_user.is_authenticated:
            return {"message": "Authentication required. Please log in."}, 401
        return _satellite_archive(Satellite.get_by_cospar(cospar), "cospar", cospar)