import json
import math
import sqlite3
from typing import Any, Optional, List, Dict, Tuple, TypedDict, Union
from app.config.settings import DATABASE_PATH
from app.logging.setup_logging import get_logger

logger = get_logger(__name__)

# Type definitions
ClusterId = str
ClusterName = str


class ClusterData(TypedDict):
    """Represents the full clusters table structure"""

    cluster_id: ClusterId
    cluster_name: Optional[ClusterName]
    face_image_base64: Optional[str]


ClusterMap = Dict[ClusterId, ClusterData]


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DATABASE_PATH)
    # Ensure ON DELETE CASCADE and other FKs are enforced
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def db_create_clusters_table() -> None:
    """Create the face_clusters table if it doesn't exist."""
    conn = None
    try:
        conn = sqlite3.connect(DATABASE_PATH)
        cursor = conn.cursor()
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS face_clusters (
                cluster_id TEXT PRIMARY KEY,
                cluster_name TEXT,
                face_image_base64 TEXT
            )
        """
        )
        conn.commit()
    finally:
        if conn is not None:
            conn.close()


def db_delete_all_clusters(cursor: Optional[sqlite3.Cursor] = None) -> int:
    """
    Delete all clusters from the database.

    Args:
        cursor: Optional existing database cursor. If None, creates a new connection.

    Returns:
        Number of deleted clusters
    """
    own_connection = cursor is None
    if own_connection:
        conn = sqlite3.connect(DATABASE_PATH)
        cursor = conn.cursor()

    try:
        cursor.execute("DELETE FROM face_clusters")
        deleted_count = cursor.rowcount
        if own_connection:
            conn.commit()
        return deleted_count
    except sqlite3.Error as e:
        if own_connection:
            conn.rollback()
        logger.error(f"Error deleting all clusters: {e}")
        raise
    finally:
        if own_connection:
            conn.close()


def db_insert_clusters_batch(
    clusters: List[ClusterData], cursor: Optional[sqlite3.Cursor] = None
) -> List[ClusterId]:
    """
    Insert multiple clusters into the database in batch.

    Args:
        clusters: List of ClusterData objects containing cluster information.
        cursor: Optional existing database cursor. If None, creates a new connection.

    Returns:
        List of cluster IDs of the newly created clusters
    """
    if not clusters:
        return []

    own_connection = cursor is None
    if own_connection:
        conn = sqlite3.connect(DATABASE_PATH)
        cursor = conn.cursor()

    try:
        cluster_ids = []
        insert_data = []

        for cluster in clusters:
            cluster_id = cluster.get("cluster_id")
            cluster_name = cluster.get("cluster_name")
            face_image_base64 = cluster.get("face_image_base64")

            insert_data.append((cluster_id, cluster_name, face_image_base64))
            cluster_ids.append(cluster_id)

        cursor.executemany(
            """
            INSERT INTO face_clusters (cluster_id, cluster_name, face_image_base64)
            VALUES (?, ?, ?)
            """,
            insert_data,
        )

        if own_connection:
            conn.commit()
        return cluster_ids
    except sqlite3.Error as e:
        if own_connection:
            conn.rollback()
        logger.error(f"Error inserting clusters batch: {e}")
        raise
    finally:
        if own_connection:
            conn.close()


def db_get_cluster_by_id(cluster_id: ClusterId) -> Optional[ClusterData]:
    """
    Retrieve a cluster by its ID.

    Args:
        cluster_id: The ID of the cluster to retrieve

    Returns:
        ClusterData if found, None otherwise
    """
    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()

    try:
        cursor.execute(
            "SELECT cluster_id, cluster_name, face_image_base64 FROM face_clusters WHERE cluster_id = ?",
            (cluster_id,),
        )

        row = cursor.fetchone()

        if row:
            return ClusterData(
                cluster_id=row[0], cluster_name=row[1], face_image_base64=row[2]
            )
        return None
    finally:
        conn.close()


def db_get_all_clusters() -> List[ClusterData]:
    """
    Retrieve all clusters from the database.

    Returns:
        List of ClusterData objects
    """
    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()

    try:
        cursor.execute(
            "SELECT cluster_id, cluster_name, face_image_base64 FROM face_clusters ORDER BY cluster_id"
        )

        rows = cursor.fetchall()

        clusters = []
        for row in rows:
            clusters.append(
                ClusterData(
                    cluster_id=row[0], cluster_name=row[1], face_image_base64=row[2]
                )
            )

        return clusters
    finally:
        conn.close()


def db_get_clusters_count() -> int:
    """
    Count the clusters that still have at least one photo face attached.

    Rows whose faces are all gone (e.g. after their folder was deleted) are
    excluded, matching the INNER JOIN used by the cluster listing. Callers ask
    this to decide whether any *usable* cluster exists: an orphan row cannot
    seed incremental assignment, because that matches faces against cluster
    means derived from the faces table. Those means come from photo faces only,
    so a cluster left holding just keyframe faces cannot seed it either.

    Returns:
        Number of clusters with one or more photo faces
    """
    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()

    try:
        cursor.execute(
            """
            SELECT COUNT(DISTINCT fc.cluster_id)
            FROM face_clusters fc
            INNER JOIN faces f
                ON fc.cluster_id = f.cluster_id AND f.image_id IS NOT NULL
            """
        )
        return cursor.fetchone()[0]
    finally:
        conn.close()


def db_update_cluster(
    cluster_id: ClusterId,
    cluster_name: Optional[ClusterName] = None,
    conn: Optional[sqlite3.Connection] = None,
) -> bool:
    """
    Update an existing cluster.

    Args:
        cluster_id: The ID of the cluster to update
        cluster_name: New cluster name (optional)
        conn: Optional existing database connection. If None, creates a new connection.

    Returns:
        True if the cluster was updated, False if not found
    """
    # Use provided connection or create a new one
    own_connection = conn is None
    if own_connection:
        conn = sqlite3.connect(DATABASE_PATH)

    cursor = conn.cursor()

    try:
        # Build the update query dynamically based on provided parameters
        update_fields = []
        update_values = []

        if cluster_name is not None:
            update_fields.append("cluster_name = ?")
            update_values.append(cluster_name)

        if not update_fields:
            return False

        update_values.append(cluster_id)

        cursor.execute(
            f"UPDATE face_clusters SET {', '.join(update_fields)} WHERE cluster_id = ?",
            update_values,
        )

        updated = cursor.rowcount > 0
        conn.commit()
        return updated
    finally:
        conn.close()


def db_get_all_clusters_with_face_counts() -> (
    List[Dict[str, Union[str, Optional[str], int]]]
):
    """
    Retrieve all clusters with their face counts and stored face images.
    Ordered by prominence: avg detection confidence weighted by log of face count,
    so frequently-photographed people (likely the device owner) rank first
    without letting large low-quality clusters outrank clean ones.

    face_count and the ranking are photo-only: the UI labels the number "N photos",
    and keyframe faces attach to a cluster without defining it. Videos are counted
    separately.

    Returns:
        List of dictionaries containing cluster_id, cluster_name, face_count,
        video_count, and face_image_base64
    """
    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()

    try:
        cursor.execute(
            """
            SELECT
                fc.cluster_id,
                fc.cluster_name,
                COUNT(f.image_id) as face_count,
                fc.face_image_base64,
                COALESCE(AVG(CASE WHEN f.image_id IS NOT NULL THEN f.confidence END), 0)
                    as avg_confidence,
                COUNT(DISTINCT vf.video_id) as video_count
            FROM face_clusters fc
            INNER JOIN faces f ON fc.cluster_id = f.cluster_id
            LEFT JOIN video_frames vf ON f.frame_id = vf.id
            GROUP BY fc.cluster_id, fc.cluster_name, fc.face_image_base64
            -- Keyframe faces alone don't define a person; see db_get_clusters_count
            HAVING COUNT(f.image_id) > 0
            """
        )

        rows = cursor.fetchall()

        clusters = []
        for row in rows:
            (
                cluster_id,
                cluster_name,
                face_count,
                face_image_base64,
                avg_conf,
                video_count,
            ) = row
            clusters.append(
                {
                    "cluster_id": cluster_id,
                    "cluster_name": cluster_name,
                    "face_count": face_count,
                    "video_count": video_count,
                    "face_image_base64": face_image_base64,
                    "_score": avg_conf * math.log2(1 + face_count),
                }
            )

        clusters.sort(key=lambda c: c["_score"], reverse=True)
        for cluster in clusters:
            del cluster["_score"]
        return clusters
    finally:
        conn.close()


def db_safe_json_loads(raw: Optional[str]) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError, ValueError, RecursionError):
        return None


def db_get_images_by_cluster_id(
    cluster_id: ClusterId,
) -> List[Dict[str, Union[str, int]]]:
    """
    Get all images that contain faces belonging to a specific cluster.

    Args:
        cluster_id: The ID of the cluster to get images for

    Returns:
        List of dictionaries containing image data with face information
    """
    conn = sqlite3.connect(DATABASE_PATH)
    cursor = conn.cursor()

    try:
        cursor.execute(
            """
            SELECT DISTINCT 
                i.id as image_id,
                i.path as image_path,
                i.thumbnailPath as thumbnail_path,
                i.metadata,
                f.face_id,
                f.confidence,
                f.bbox
            FROM images i
            INNER JOIN faces f ON i.id = f.image_id
            WHERE f.cluster_id = ?
            ORDER BY i.path, f.confidence DESC
            """,
            (cluster_id,),
        )

        rows = cursor.fetchall()

        # One row per image: keep only the highest-confidence face
        seen_image_ids = set()
        images = []
        for row in rows:
            (
                image_id,
                image_path,
                thumbnail_path,
                metadata,
                face_id,
                confidence,
                bbox_json,
            ) = row

            if image_id in seen_image_ids:
                continue
            seen_image_ids.add(image_id)

            parsed_metadata = db_safe_json_loads(metadata)
            metadata_dict = (
                parsed_metadata if isinstance(parsed_metadata, dict) else None
            )
            parsed_bbox = db_safe_json_loads(bbox_json)
            bbox = parsed_bbox if isinstance(parsed_bbox, dict) else None

            images.append(
                {
                    "image_id": image_id,
                    "image_path": image_path,
                    "thumbnail_path": thumbnail_path,
                    "metadata": metadata_dict,
                    "face_id": face_id,
                    "confidence": confidence,
                    "bbox": bbox,
                }
            )

        return images
    finally:
        conn.close()


def db_get_video_ids_by_cluster_id(cluster_id: ClusterId) -> List[str]:
    """
    Videos in which this cluster's person was found, best match first.

    One row per video however many keyframes they appear in; the caller turns
    these into full records with db_get_videos_by_ids.
    """
    conn = _connect()
    try:
        rows = conn.execute(
            """
            SELECT vf.video_id
            FROM faces f
            INNER JOIN video_frames vf ON f.frame_id = vf.id
            WHERE f.cluster_id = ?
            GROUP BY vf.video_id
            ORDER BY MAX(f.confidence) DESC
            """,
            (cluster_id,),
        ).fetchall()
        return [row[0] for row in rows]
    finally:
        conn.close()


def db_get_images_by_face_clusters(
    cluster_ids: List[str],  # TEXT UUIDs — NOT integers
    match_mode: str = "match_any",  # "match_any" | "match_all"
) -> List[Dict]:
    """
    Return images containing the requested face cluster identities,
    ranked by how many of those identities appear in each image.
    """
    if not cluster_ids:
        return []

    placeholders = ", ".join("?" * len(cluster_ids))
    params: list = list(cluster_ids)

    base_sql = f"""
        SELECT
            i.id            AS image_id,
            i.path          AS image_path,
            i.thumbnailPath AS thumbnail_path,
            i.metadata,
            COUNT(DISTINCT f.cluster_id) AS match_count
        FROM images i
        INNER JOIN faces f ON i.id = f.image_id
        WHERE f.cluster_id IN ({placeholders})
        GROUP BY i.id, i.path, i.thumbnailPath, i.metadata
        {{having}}
        ORDER BY match_count DESC
    """

    if match_mode == "match_all":
        having = "HAVING COUNT(DISTINCT f.cluster_id) = ?"
        params.append(len(cluster_ids))
    else:
        having = ""

    sql = base_sql.format(having=having)

    conn = sqlite3.connect(DATABASE_PATH)
    try:
        cursor = conn.cursor()
        cursor.execute(sql, params)
        rows = cursor.fetchall()
        results = []
        for row in rows:
            image_id, image_path, thumbnail_path, metadata_raw, match_count = row
            parsed_metadata = db_safe_json_loads(metadata_raw)
            metadata = parsed_metadata if isinstance(parsed_metadata, dict) else None
            results.append(
                {
                    "image_id": image_id,
                    "image_path": image_path,
                    "thumbnail_path": thumbnail_path,
                    "metadata": metadata,
                    "match_count": match_count,
                }
            )
        return results
    finally:
        conn.close()


def db_get_video_matches_by_face_clusters(
    cluster_ids: List[str],
    match_mode: str = "match_any",
) -> List[Tuple[str, int]]:
    """
    (video_id, match_count) for videos the requested identities were found in,
    ranked like db_get_images_by_face_clusters. The caller turns the ids into
    full records with db_get_videos_by_ids.
    """
    if not cluster_ids:
        return []

    placeholders = ", ".join("?" * len(cluster_ids))
    params: list = list(cluster_ids)
    having = ""
    if match_mode == "match_all":
        having = "HAVING COUNT(DISTINCT f.cluster_id) = ?"
        params.append(len(cluster_ids))

    conn = _connect()
    try:
        rows = conn.execute(
            f"""
            SELECT vf.video_id, COUNT(DISTINCT f.cluster_id) AS match_count
            FROM faces f
            INNER JOIN video_frames vf ON f.frame_id = vf.id
            WHERE f.cluster_id IN ({placeholders})
            GROUP BY vf.video_id
            {having}
            ORDER BY match_count DESC
            """,
            params,
        ).fetchall()
        return [(row[0], row[1]) for row in rows]
    finally:
        conn.close()
