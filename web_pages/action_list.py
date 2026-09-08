# web_pages/action_list.py
# ------------------------------------------------------------
# 原子动作管理页（WKWebView 版，替代 action_list_manager.ActionListManagerWindow 原生窗口）
#
# 功能等价：
#   - 列出某宠物所有原子动作（assets/<pet>/<name>/ 目录，排除 photo/persona/sequences 等）
#   - 新增 / 重命名 / 删除 动作
#   - 上传视频（pet.mp4）+ 自动用 ffmpeg 生成 120×120 缩略图
#   - 生成序列（4 步 ffmpeg 流水线：去水印 → 切帧 → 去背景 → 缩放）
#   - 打开文件夹 / QuickTime 播放视频 / 用系统预览器打开首/尾帧
#
# 数据：assets/<pet>/<name>/{pet.mp4, thumb.png, action/frame_*.png, generate_config.json,
#                       frames_input/, frames_output/}
# 桥接动作：
#   add / rename / delete / upload_video / generate / open_folder /
#   play_video / preview_frame / refresh
# ------------------------------------------------------------
import os
import sys
import json
import base64
import shutil
import subprocess
import threading
import glob

import AppKit
import Foundation

from config import ASSETS_DIR, BASE_DIR
from web_pages.base import register_page


# 与原 action_list_manager.EXCLUDE_NAMES 完全一致 —— 列举 pet 根目录时排除这些非动作项
EXCLUDE_NAMES = {"photo.png", "persona.txt", "sequences.json", "sequence.txt", ".DS_Store", "sessions"}

# 视频缩略图最大边长（px）。原 ffmpeg scale=120 force crop=120x120，Web 端不需要这么小（侧栏预览），
# 240 已足够清晰 + 节省 base64 体积。
THUMB_MAX_DIM = 240

# 生成序列默认参数（原 action_list_manager 的 fallback 值一致）
DEFAULT_GEN_CONFIG = {
    "enable_watermark": False,
    "watermark": {
        "top_left": False, "top_right": False,
        "bottom_left": False, "bottom_right": False,
        "tl_width": "0", "tl_height": "0",
        "tr_width": "0", "tr_height": "0",
        "bl_width": "0", "bl_height": "0",
        "br_width": "0", "br_height": "0",
    },
    "enable_split": True,
    "fps": "12",
    "enable_bg_remove": True,
    "colors": "80,125,73",  # 默认绿色背景（原默认）
    "mode": "canvas",
    "simple_w": "1500",
    "canvas_w": "150",
    "canvas_h": "200",
    "top_margin": "0",
    "hard_dist": "30",
    "feather_dist": "50",
    "enable_scale": True,
}


# ============== 辅助 ==============
def _img_to_data_url(path, max_dim=THUMB_MAX_DIM):
    """读图 → 缩放 → PNG base64 dataURL（避开 WKWebView file:// 限制）。
    单张图上限 ~4MB，避免 base64 太大拖慢 WKWebView 桥接。
    """
    if not path or not os.path.exists(path):
        return None
    try:
        size_kb = os.path.getsize(path)
        if size_kb <= 0:
            return None
    except Exception:
        return None
    try:
        img = AppKit.NSImage.alloc().initWithContentsOfFile_(path)
        if not img:
            return None
        size = img.size()
        if size.width <= 0 or size.height <= 0:
            return None
        long_side = max(size.width, size.height)
        scale_ratio = min(max_dim / long_side, 1.0) if long_side > max_dim else 1.0
        new_w = max(1, int(round(size.width * scale_ratio)))
        new_h = max(1, int(round(size.height * scale_ratio)))
        new_img = AppKit.NSImage.alloc().initWithSize_(Foundation.NSMakeSize(new_w, new_h))
        new_img.lockFocus()
        img.drawInRect_fromRect_operation_fraction_(
            Foundation.NSMakeRect(0, 0, new_w, new_h),
            Foundation.NSMakeRect(0, 0, size.width, size.height),
            AppKit.NSCompositeSourceOver, 1.0)
        new_img.unlockFocus()
        tiff = new_img.TIFFRepresentation()
        if not tiff:
            return None
        bmp = AppKit.NSBitmapImageRep.imageRepWithData_(tiff)
        if not bmp:
            return None
        png = bmp.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, None)
        if not png:
            return None
        b64 = base64.b64encode(png).decode("ascii")
        return "data:image/png;base64,%s" % b64
    except Exception:
        return None


def _video_thumb_to_data_url(video_path, max_dim=THUMB_MAX_DIM):
    """用 ffmpeg 从视频抽 1 帧 + 缩放 → PNG base64 dataURL。
    与原 _generate_thumbnail 不同：原版只写盘，Web 端要的是内存 dataURL。
    """
    if not video_path or not os.path.exists(video_path):
        return None
    cmd = [
        "ffmpeg", "-y", "-i", video_path,
        "-vframes", "1",
        "-vf", f"scale={max_dim}:{max_dim}:force_original_aspect_ratio=decrease",
        "-f", "image2pipe", "-vcodec", "png", "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, check=True)
        b64 = base64.b64encode(proc.stdout).decode("ascii")
        return "data:image/png;base64,%s" % b64
    except Exception:
        return None


def _generate_thumbnail_to_disk(video_path, thumb_path, size=120):
    """原 action_list_manager.generate_thumbnail 兼容版 —— 上传视频后写盘缓存。"""
    cmd = [
        "ffmpeg", "-y", "-i", video_path,
        "-vframes", "1",
        "-vf", f"scale={size}:{size}:force_original_aspect_ratio=increase,crop={size}:{size}",
        "-f", "image2", thumb_path,
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True)
        return True
    except Exception:
        return False


def _load_gen_config(action_dir):
    config_path = os.path.join(action_dir, "generate_config.json")
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def _save_gen_config(action_dir, config):
    config_path = os.path.join(action_dir, "generate_config.json")
    with open(config_path, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)


def _push(win, obj):
    try:
        js = "window.applyData(%s);" % json.dumps(obj, ensure_ascii=True)
        win._webview.evaluateJavaScript_completionHandler_(js, None)
    except Exception:
        import traceback
        traceback.print_exc()


def _list_actions(pet_system):
    """列举某宠物的所有原子动作目录名。"""
    pet_dir = os.path.join(ASSETS_DIR, pet_system)
    actions = []
    if os.path.isdir(pet_dir):
        for name in os.listdir(pet_dir):
            full_path = os.path.join(pet_dir, name)
            if os.path.isdir(full_path) and name not in EXCLUDE_NAMES:
                actions.append(name)
    actions.sort()
    return actions


def _build_action_payload(pet_system, action_name):
    """构造单个动作的完整数据。"""
    pet_dir = os.path.join(ASSETS_DIR, pet_system)
    action_dir = os.path.join(pet_dir, action_name)
    video_path = os.path.join(action_dir, "pet.mp4")
    thumb_path = os.path.join(action_dir, "thumb.png")
    action_sub = os.path.join(action_dir, "action")

    frames = sorted(glob.glob(os.path.join(action_sub, "frame_*.png"))) if os.path.isdir(action_sub) else []
    first_frame = frames[0] if frames else None
    last_frame = frames[-1] if len(frames) > 1 else (frames[0] if frames else None)

    # 视频缩略图：优先用磁盘缓存 thumb.png（上传时已生成），否则实时抽帧
    thumb_url = None
    if os.path.exists(thumb_path):
        thumb_url = _img_to_data_url(thumb_path)
    if not thumb_url and os.path.exists(video_path):
        thumb_url = _video_thumb_to_data_url(video_path)

    return {
        "name": action_name,
        "has_video": os.path.exists(video_path),
        "video_size_kb": int(os.path.getsize(video_path) / 1024) if os.path.exists(video_path) else 0,
        "thumb": thumb_url,
        "first_frame": _img_to_data_url(first_frame) if first_frame else None,
        "last_frame": _img_to_data_url(last_frame) if last_frame else None,
        "frame_count": len(frames),
        "gen_config": _load_gen_config(action_dir),
    }


def _build_payload(ctx):
    ctx = ctx or {}
    pet_system = ctx.get("pet_system") or ""
    actions = []
    for name in _list_actions(pet_system):
        try:
            actions.append(_build_action_payload(pet_system, name))
        except Exception:
            import traceback
            traceback.print_exc()
            actions.append({"name": name, "error": True})
    return {
        "pet_system": pet_system,
        "display_name": ctx.get("display_name") or pet_system,
        "actions": actions,
        "default_gen": DEFAULT_GEN_CONFIG,
    }


def load_data(win, controller):
    return _build_payload(win._ctx)


def _reload(win):
    obj = _build_payload(win._ctx)
    _push(win, obj)


# ============== 桥接 handler ==============
def handle(win, controller, msg):
    action = msg.get("action")
    pet_system = (win._ctx.get("pet_system") or "").strip()
    if not pet_system:
        win._toast("缺少宠物标识", True)
        return
    pet_dir = os.path.join(ASSETS_DIR, pet_system)

    if action == "refresh":
        _reload(win)
        return

    if action == "add":
        new_name = (msg.get("name") or "").strip()
        if not new_name:
            win._toast("动作名不能为空", True)
            return
        if new_name in EXCLUDE_NAMES:
            win._toast("该名称为保留字", True)
            return
        action_dir = os.path.join(pet_dir, new_name)
        if os.path.exists(action_dir):
            win._toast("动作已存在：%s" % new_name, True)
            return
        try:
            os.makedirs(os.path.join(action_dir, "action"), exist_ok=True)
        except Exception:
            import traceback
            traceback.print_exc()
            win._toast("创建失败", True)
            return
        win._toast("已新建动作 %s" % new_name)
        _reload(win)
        return

    if action == "rename":
        old_name = msg.get("old") or ""
        new_name = (msg.get("new") or "").strip()
        if not old_name or not new_name or new_name == old_name:
            return
        src = os.path.join(pet_dir, old_name)
        dst = os.path.join(pet_dir, new_name)
        if not os.path.exists(src):
            win._toast("原动作不存在", True)
            return
        if os.path.exists(dst):
            win._toast("目标名称已存在", True)
            return
        try:
            os.rename(src, dst)
        except Exception:
            import traceback
            traceback.print_exc()
            win._toast("重命名失败", True)
            return
        win._toast("已重命名为 %s" % new_name)
        _reload(win)
        return

    if action == "delete":
        target = msg.get("name") or ""
        action_dir = os.path.join(pet_dir, target)
        if not os.path.exists(action_dir):
            win._toast("动作不存在", True)
            _reload(win)
            return
        try:
            shutil.rmtree(action_dir)
        except Exception:
            import traceback
            traceback.print_exc()
            win._toast("删除失败", True)
            return
        win._toast("已删除 %s" % target)
        _reload(win)
        return

    if action == "upload_video":
        target = msg.get("name") or ""
        action_dir = os.path.join(pet_dir, target)
        if not os.path.exists(action_dir):
            win._toast("动作不存在", True)
            return

        def _on_pick(src_path):
            try:
                video_dst = os.path.join(action_dir, "pet.mp4")
                shutil.copy2(src_path, video_dst)
                # 写盘 thumb + 推送 dataURL 给前端
                thumb_path = os.path.join(action_dir, "thumb.png")
                _generate_thumbnail_to_disk(video_dst, thumb_path, 120)
            except Exception:
                import traceback
                traceback.print_exc()
                win._toast("上传失败", True)
                return
            win._toast("已上传视频 ✓")
            _reload(win)

        win._pick_file_sheet(allowed_types=["mp4", "mov", "m4v"], on_pick=_on_pick)
        return

    if action == "open_folder":
        target = msg.get("name") or ""
        action_dir = os.path.join(pet_dir, target)
        if os.path.exists(action_dir):
            subprocess.Popen(["open", action_dir])
        return

    if action == "play_video":
        target = msg.get("name") or ""
        video_path = os.path.join(pet_dir, target, "pet.mp4")
        if os.path.exists(video_path):
            subprocess.Popen(["open", "-a", "QuickTime Player", video_path])
        else:
            win._toast("视频不存在", True)
        return

    if action == "preview_frame":
        target = msg.get("name") or ""
        which = msg.get("which") or "first"
        action_sub = os.path.join(pet_dir, target, "action")
        frames = sorted(glob.glob(os.path.join(action_sub, "frame_*.png")))
        if not frames:
            win._toast("暂无帧", True)
            return
        path = frames[0] if which == "first" else frames[-1]
        if os.path.exists(path):
            subprocess.Popen(["open", path])
        return

    if action == "generate":
        target = msg.get("name") or ""
        gen_params = msg.get("params") or {}
        action_dir = os.path.join(pet_dir, target)
        if not os.path.exists(action_dir):
            win._toast("动作不存在", True)
            return
        video_path = os.path.join(action_dir, "pet.mp4")
        if not os.path.exists(video_path):
            win._toast("请先上传视频", True)
            return
        win._toast("开始生成...")
        threading.Thread(target=_do_generate, args=(win, controller, pet_system, target, gen_params),
                         daemon=True).start()
        return

    # 未知 action —— 静默忽略
    win._toast("未知操作：%s" % action, True)


# ============== 生成序列（4 步 ffmpeg 流水线） ==============
def _do_generate(win, controller, pet_system, action_name, params):
    """从原 action_list_manager._doGenerateThread 等价迁移。
    4 步：watermark → split fps → bg remove (subprocess remove_bg_multicolor.py) → scale (resize_images.py)
    """
    pet_dir = os.path.join(ASSETS_DIR, pet_system)
    action_dir = os.path.join(pet_dir, action_name)
    video_path = os.path.join(action_dir, "pet.mp4")
    frames_input = os.path.join(action_dir, "frames_input")
    frames_output = os.path.join(action_dir, "frames_output")
    action_output = os.path.join(action_dir, "action")

    enable_watermark = bool(params.get("enable_watermark", False))
    watermark = params.get("watermark") or {}
    enable_split = bool(params.get("enable_split", True))
    fps = str(params.get("fps") or "12")
    enable_bg = bool(params.get("enable_bg_remove", True))
    colors_str = str(params.get("colors") or "80,125,73")
    mode = str(params.get("mode") or "canvas")
    simple_w = str(params.get("simple_w") or "1500")
    canvas_w = str(params.get("canvas_w") or "150")
    canvas_h = str(params.get("canvas_h") or "200")
    top_margin = str(params.get("top_margin") or "0")
    hard_dist = str(params.get("hard_dist") or "30")
    feather_dist = str(params.get("feather_dist") or "50")
    enable_scale = bool(params.get("enable_scale", True))

    # STEP 1: 去水印
    current_video = video_path
    if enable_watermark:
        try:
            probe_cmd = ["ffprobe", "-v", "error", "-select_streams", "v:0",
                         "-show_entries", "stream=width,height", "-of", "csv=p=0", video_path]
            out = subprocess.run(probe_cmd, capture_output=True, text=True, check=True).stdout.strip()
            vid_w, vid_h = [int(x) for x in out.split(",")]
        except Exception as e:
            _finish_generate(win, False, "无法获取视频尺寸: %s" % e)
            return
        delogo_parts = []
        corners_def = [
            ("tl", watermark.get("top_left", False), 0, 0,
             watermark.get("tl_width", "0"), watermark.get("tl_height", "0")),
            ("tr", watermark.get("top_right", False), vid_w, 0,
             watermark.get("tr_width", "0"), watermark.get("tr_height", "0")),
            ("bl", watermark.get("bottom_left", False), 0, vid_h,
             watermark.get("bl_width", "0"), watermark.get("bl_height", "0")),
            ("br", watermark.get("bottom_right", False), vid_w, vid_h,
             watermark.get("br_width", "0"), watermark.get("br_height", "0")),
        ]
        for name, enabled, base_x, base_y, w_str, h_str in corners_def:
            if not enabled:
                continue
            try:
                w = int(w_str) if w_str and w_str.isdigit() else 0
                h = int(h_str) if h_str and h_str.isdigit() else 0
            except Exception:
                w, h = 0, 0
            if w <= 0 or h <= 0:
                continue
            if name in ("tr", "br"):
                x = base_x - w
            else:
                x = base_x
            if name in ("bl", "br"):
                y = base_y - h
            else:
                y = base_y
            x = max(1, min(x, vid_w - w - 1))
            y = max(1, min(y, vid_h - h - 1))
            if w + x > vid_w - 1:
                w = vid_w - x - 1
            if h + y > vid_h - 1:
                h = vid_h - y - 1
            if w % 2:
                w -= 1
            if h % 2:
                h -= 1
            if w <= 0 or h <= 0:
                continue
            delogo_parts.append(f"delogo=x={x}:y={y}:w={w}:h={h}:show=0")
        if delogo_parts:
            vf = ",".join(delogo_parts)
            wm_video = os.path.join(action_dir, "pet_nowm.mp4")
            cmd = ["ffmpeg", "-y", "-i", video_path, "-vf", vf, "-c:a", "copy", wm_video]
            try:
                subprocess.run(cmd, check=True, capture_output=True)
            except subprocess.CalledProcessError as e:
                err = e.stderr.decode() if e.stderr else str(e)
                _finish_generate(win, False, "去水印失败: %s" % err)
                return
            current_video = wm_video

    # STEP 2: 切帧
    if enable_split:
        if os.path.exists(frames_input):
            shutil.rmtree(frames_input)
        os.makedirs(frames_input, exist_ok=True)
        ffmpeg_cmd = ["ffmpeg", "-y", "-i", current_video, "-vf", f"fps={fps}",
                      os.path.join(frames_input, "frame_%04d.png")]
        try:
            subprocess.run(ffmpeg_cmd, check=True, capture_output=True)
        except subprocess.CalledProcessError as e:
            err = e.stderr.decode() if e.stderr else str(e)
            _finish_generate(win, False, "FFmpeg 切帧失败: %s" % err)
            return
    else:
        if not os.path.isdir(frames_input) or not os.listdir(frames_input):
            os.makedirs(frames_input, exist_ok=True)
            ffmpeg_cmd = ["ffmpeg", "-y", "-i", current_video, "-vframes", "1",
                          os.path.join(frames_input, "frame_0001.png")]
            try:
                subprocess.run(ffmpeg_cmd, check=True, capture_output=True)
            except subprocess.CalledProcessError:
                pass

    # STEP 3: 去背景
    if enable_bg:
        if os.path.exists(frames_output):
            shutil.rmtree(frames_output)
        os.makedirs(frames_output, exist_ok=True)
        env_bg = os.environ.copy()
        env_bg["REMOVE_BG_COLORS"] = colors_str
        env_bg["HARD_DISTANCE"] = hard_dist
        env_bg["FEATHER_DISTANCE"] = feather_dist
        env_bg["DISABLE_GREEN_CHECK"] = "1"
        bg_script = os.path.join(BASE_DIR, "assets", "remove_bg_multicolor.py")
        try:
            subprocess.run([sys.executable, bg_script, pet_system, action_name],
                           cwd=BASE_DIR, env=env_bg, check=True, capture_output=True)
        except subprocess.CalledProcessError as e:
            err = e.stderr.decode() if e.stderr else str(e)
            _finish_generate(win, False, "去背景失败: %s" % err)
            return
    else:
        if os.path.exists(frames_output):
            shutil.rmtree(frames_output)
        shutil.copytree(frames_input, frames_output)

    # STEP 4: 缩放
    if enable_scale:
        if os.path.exists(action_output):
            shutil.rmtree(action_output)
        os.makedirs(action_output, exist_ok=True)
        env_scale = os.environ.copy()
        env_scale["RESIZE_MODE"] = mode
        env_scale["SIMPLE_WIDTH"] = simple_w
        env_scale["CANVAS_WIDTH"] = canvas_w
        env_scale["CANVAS_HEIGHT"] = canvas_h
        env_scale["IMAGE_WIDTH"] = canvas_w
        env_scale["TOP_MARGIN"] = top_margin
        resize_script = os.path.join(BASE_DIR, "assets", "resize_images.py")
        try:
            subprocess.run([sys.executable, resize_script, pet_system, action_name],
                           cwd=BASE_DIR, env=env_scale, check=True, capture_output=True)
        except subprocess.CalledProcessError as e:
            err = e.stderr.decode() if e.stderr else str(e)
            _finish_generate(win, False, "缩放失败: %s" % err)
            return
    else:
        if os.path.exists(action_output):
            shutil.rmtree(action_output)
        shutil.copytree(frames_output, action_output)

    # 保存配置
    _save_gen_config(action_dir, {
        "colors": colors_str, "mode": mode, "simple_width": simple_w,
        "canvas_width": canvas_w, "canvas_height": canvas_h, "top_margin": top_margin,
        "hard_distance": hard_dist, "feather_distance": feather_dist, "fps": fps,
        "enable_watermark": enable_watermark, "watermark": watermark,
        "enable_bg_remove": enable_bg, "enable_split": enable_split, "enable_scale": enable_scale,
    })

    _finish_generate(win, True, "动作序列生成完成！")


def _finish_generate(win, ok, msg):
    """主线程上 toast + reload（线程安全）。"""
    def _go():
        try:
            win._toast(msg, not ok)
            if ok:
                _reload(win)
        except Exception:
            pass
    try:
        win.performSelectorOnMainThread_withObject_waitUntilDone_("_doToastAndReload:", None, False)
    except Exception:
        pass
    # 直接走主线程（web_pages/base 已 loadHTMLString 在主线程，桥接回调也是主线程；
    # 但 _do_generate 是后台线程，所以这里显式回主线程）
    AppKit.NSOperationQueue.mainQueue().addOperationWithBlock_(_go)


# 注册 —— Web 入口页面
register_page(
    page_id="action_list",
    title="原子动作管理",
    html_filename="action_list.html",
    width=1100,
    height=760,
    module=sys.modules[__name__],
)