/* ============================================================
 * 图片压缩：壁纸上传前先压一道，避免把几 MB 的 base64 塞进设置。
 * ============================================================ */

export function compressImage(file, maxW = 1600, q = 0.85) {
  return new Promise((resolve, reject) => {
    const fr = new FileReader();
    fr.onload = () => {
      const img = new Image();
      img.onload = () => {
        let { width: w, height: h } = img;
        if (w > maxW) { h = h * (maxW / w); w = maxW; }
        const c = document.createElement('canvas');
        c.width = w; c.height = h;
        c.getContext('2d').drawImage(img, 0, 0, w, h);
        try {
          const dataUrl = c.toDataURL('image/jpeg', q);
          if (dataUrl.length > 5 * 1024 * 1024 && q > 0.5) {
            return resolve(compressImage(file, maxW * 0.85, q - 0.15));
          }
          resolve(dataUrl);
        } catch (err) { reject(err); }
      };
      img.onerror = () => reject(new Error('图片加载失败'));
      img.src = fr.result;
    };
    fr.onerror = () => reject(new Error('文件读取失败'));
    fr.readAsDataURL(file);
  });
}
