"""土地业务层：对应 LandController。

查询接口公开可见；新增/修改要 multipart 上传 landFiles + imageFiles，
会把文件写到存储根目录，删土地时后端会连文件夹一起清掉，适合做"现建现删"的沙箱数据。
"""
import json

from services.product_service import TINY_PNG

# 资料文件只要求文件名带后缀：后端按后缀重命名后打包成 zip，内容不参与业务
_LAND_FILE = b"cloudland order sandbox"


class LandService:
    def __init__(self, client):
        self.client = client

    def create(self, land: dict):
        """新增土地（ADMIN_RULES）。

        两个文件参数都是数组且必传：后端 selectById 依赖图片与资料 zip 两个
        cloudland_file 行，缺一个就会在回读时 NPE。用最小合法文件即可。
        """
        return self.client.post(
            "/land",
            data={"land": json.dumps(land, ensure_ascii=False)},
            files=[
                ("landFiles", ("land.txt", _LAND_FILE, "text/plain")),
                ("imageFiles", ("land.png", TINY_PNG, "image/png")),
            ],
        )

    def update(self, land: dict):
        """修改土地（ADMIN_RULES）。不传文件时后端只做 updateById，可用于状态回滚。"""
        return self.client.put(
            "/land",
            data={"land": json.dumps(land, ensure_ascii=False)},
        )

    def get_by_id(self, land_id: int):
        """土地详情（公开接口，拦截器白名单 GET /land/{id}）。"""
        return self.client.get(f"/land/{land_id}")

    def page(self, land: dict = None, page_num: int = 1, page_size: int = 5):
        """土地分页（公开接口，拦截器白名单 POST /land/page）。"""
        return self.client.post(
            "/land/page",
            data={
                "pageNum": page_num,
                "pageSize": page_size,
                "land": json.dumps(land or {}, ensure_ascii=False),
            },
        )

    def delete(self, ids):
        """批量删除土地（ADMIN_RULES）。"""
        return self.client.delete("/land", json=list(ids))
