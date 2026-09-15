from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, asdict, field
from enum import Enum
from pathlib import Path
import hashlib
from PIL import Image
from .validators import validate_schema


class AssetStatus(str, Enum):
    AVAILABLE = 'AVAILABLE'
    MODEL_GENERATED = 'MODEL_GENERATED'
    UNKNOWN = 'UNKNOWN'
    OPTIONAL = 'OPTIONAL'


@dataclass
class Asset:
    asset_id: str
    category: str
    status: AssetStatus = AssetStatus.UNKNOWN
    path_or_ref: str | None = None
    notes: str | None = None
    user_confirmed_missing: bool = False
    image_paths: list[str] = field(default_factory=list)
    image_hashes: dict[str, str] = field(default_factory=dict)
    visual_review: dict | None = None
    generation_constraints: list[str] = field(default_factory=list)
    critical: bool = True

    def to_dict(self):
        return {**asdict(self), 'status': AssetStatus(self.status).value}


class AssetRegistry:
    def __init__(self, manifest=None):
        self._assets = {}
        if manifest is not None:
            validate_schema('asset_manifest', manifest)
            for data in manifest['assets']:
                asset = Asset(**data)
                asset.status = AssetStatus(asset.status)
                if asset.asset_id in self._assets:
                    raise ValueError('资产 ID 重复')
                self._assets[asset.asset_id] = asset

    @property
    def assets(self):
        return deepcopy(self._assets)

    def upsert(self, asset):
        asset = deepcopy(asset)
        asset.status = AssetStatus(asset.status)
        prior = self._assets.get(asset.asset_id)
        if prior and prior.user_confirmed_missing:
            if asset.status in (AssetStatus.UNKNOWN, AssetStatus.OPTIONAL):
                raise ValueError('不能清除已确认无资产的决定并再次索取')
            asset.user_confirmed_missing = True
        if asset.status == AssetStatus.AVAILABLE:
            hashes = {path: inspect_image(path) for path in asset.image_paths}
            if hashes != asset.image_hashes:
                asset.visual_review = None
            asset.image_hashes = hashes
            # 替换图像后必须重新审阅，旧审阅不得继续使用。
            if prior and prior.image_paths != asset.image_paths:
                asset.visual_review = None
        validate_schema('asset_manifest', {'assets': [asset.to_dict()]})
        self._assets[asset.asset_id] = asset

    def confirm_missing(self, asset_id, category='other', constraints=None):
        asset = deepcopy(self._assets.get(asset_id)) or Asset(asset_id, category)
        asset.status = AssetStatus.MODEL_GENERATED
        asset.user_confirmed_missing = True
        asset.path_or_ref = None
        asset.image_paths = []
        asset.image_hashes = {}
        asset.visual_review = None
        asset.generation_constraints = constraints or asset.generation_constraints or [f'{asset_id}：按剧本功能生成；位置、尺度和风格须在当前导演方案中明确。']
        self.upsert(asset)

    def should_reask(self, asset_id):
        asset = self._assets.get(asset_id)
        return asset is None or (not asset.user_confirmed_missing and asset.status == AssetStatus.UNKNOWN)

    def pending(self, ids):
        pending = []
        for asset_id in ids:
            asset = self._assets.get(asset_id)
            if asset is None:
                raise ValueError(f'所需资产未登记：{asset_id}')
            if asset.critical and self.should_reask(asset_id):
                pending.append(asset_id)
            elif asset.status == AssetStatus.AVAILABLE and (not asset.visual_review or asset.image_hashes != {p: inspect_image(p) for p in asset.image_paths}):
                pending.append(asset_id)
        return pending

    def review(self, asset_id, review):
        asset = deepcopy(self._assets[asset_id])
        if asset.status != AssetStatus.AVAILABLE:
            raise ValueError('不能声称审阅了不存在的资产')
        if set(review.get('inspected_paths', [])) != set(asset.image_paths):
            raise ValueError('必须实际审阅全部登记图片并记录相同路径')
        if not review.get('visual_identity') or not review.get('continuity_anchors'):
            raise ValueError('视觉身份和连续性锚点不可为空')
        asset.image_hashes = {path: inspect_image(path) for path in asset.image_paths}
        asset.visual_review = deepcopy(review)
        self.upsert(asset)

    def manifest(self):
        return {'assets': [a.to_dict() for a in self._assets.values()]}

    def to_dict(self):
        return {key: value.to_dict() for key, value in self._assets.items()}


def inspect_image(path):
    """第一阶段仅确认真实图片文件；视觉语义由看图后的审核记录提供。"""
    image = Path(path)
    if not image.is_absolute() or not image.is_file():
        raise ValueError(f'图片必须是存在的绝对路径：{path}')
    data = image.read_bytes()
    header = data[:16]
    if not (header.startswith(b'\x89PNG\r\n\x1a\n') or header.startswith(b'\xff\xd8\xff') or header.startswith((b'GIF87a', b'GIF89a')) or (header[:4] == b'RIFF' and header[8:12] == b'WEBP')):
        raise ValueError('只支持 PNG / JPEG / GIF / WebP 图片；不能把文件名当作图片审阅')

    try:
        with Image.open(image) as decoded:
            decoded.verify()
        with Image.open(image) as decoded:
            decoded.load()
    except (OSError, ValueError, SyntaxError) as error:
        raise ValueError(f'图片无法解码：{path}') from error
    return hashlib.sha256(data).hexdigest()
