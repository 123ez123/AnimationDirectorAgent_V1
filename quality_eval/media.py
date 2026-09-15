"""本地画面证据检查：不生成、不上传视频，也不代替人工观看。"""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
from PIL import Image


def verify_artifact(stage,path):
    path=Path(path or '')
    if not path.is_absolute() or not path.is_file():raise ValueError('评测画面须为存在的本地绝对路径')
    if stage=='ANIMATIC' and path.suffix.lower() in {'.png','.jpg','.jpeg','.webp'}:
        try:
            with Image.open(path) as image:image.verify()
        except (OSError,ValueError) as error:raise ValueError('分镜/Animatic 图片不能解码') from error
    else:
        if path.suffix.lower() not in {'.mp4','.mov','.mkv','.webm','.gif'}:
            raise ValueError('视频评测不能使用文字文件或占位文件')
        ffprobe=shutil.which('ffprobe')
        if not ffprobe:raise ValueError('需要本地 ffprobe 检查视频证据，缺少时不标记真实视频评测')
        try:
            result=subprocess.run([ffprobe,'-v','error','-show_streams','-of','json',str(path)],capture_output=True,text=True,timeout=15)
            streams=json.loads(result.stdout).get('streams',[]) if result.returncode==0 else []
        except (OSError,subprocess.TimeoutExpired,json.JSONDecodeError) as error:raise ValueError('视频证据不能读取') from error
        if not any(s.get('codec_type')=='video' and s.get('width',0)>0 and s.get('height',0)>0 for s in streams):
            raise ValueError('文件没有可识别的视频流')
    return hashlib.sha256(path.read_bytes()).hexdigest()
