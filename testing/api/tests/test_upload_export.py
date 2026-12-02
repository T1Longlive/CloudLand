"""上传与导出接口用例：文件进出这条链路此前完全没有自动化。

为什么单列一个文件
------------------
上传/导出不是业务规则，而是"能不能用"的基础设施：
- 上传挂了：后台没法新增产品/土地，前台整站没有新内容；
- 导出挂了：运营拿不到订单报表，月底结账靠截图。
它们又都涉及 multipart 与二进制流，最容易出现"单元测试全绿、线上就是不行"的情况，
所以必须对着真实后端 + 真实文件系统验证一次。

覆盖三类事实：
1. 缺文件时必须 400 且不留脏数据（而不是 500 或静默成功）；
2. 上传后的文件真的能被静态资源地址取到（字节与上传内容一致）；
3. 导出的确实是 xlsx（zip 容器 + 表头文本），不是一段伪装的 JSON。
"""
import io
import json
import uuid
import zipfile

import allure
import pytest

from services.product_service import TINY_PNG


def _xlsx_text(content: bytes) -> str:
    """把 xlsx 里的 XML 部件拼成字符串，用于断言表头文字。

    不引入 openpyxl：这里只关心"文件是不是真的表格、有没有表头"，
    解析单元格模型属于导出功能的单元测试，不是接口契约。
    """
    assert content[:2] == b"PK", f"导出内容不是 zip/xlsx（前两字节 {content[:2]!r}）"
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        names = zf.namelist()
        assert "xl/workbook.xml" in names, f"xlsx 缺少 workbook.xml，实际部件：{names[:10]}"
        return "".join(
            zf.read(n).decode("utf-8", errors="ignore")
            for n in names
            if n.endswith(".xml")
        )


@allure.feature("上传")
class TestUploadValidation:
    @allure.story("新增产品缺少图片：400 且不落库")
    @pytest.mark.p0
    def test_product_create_without_image_is_rejected(self, admin):
        name = f"无图产品-{uuid.uuid4().hex[:8]}"
        resp = admin.client.post(
            "/product",
            data={"product": json.dumps({
                "productName": name, "description": "缺少图片应被拒绝",
                "price": 1.0, "status": 1, "num": 1, "aId": 1,
            }, ensure_ascii=False)},
            # 必须让对方看到"这是一个 multipart 请求但没带 productImg"。
            # 完全不发文件会走成非 multipart 请求，Spring 抛 MultipartException 变成 500，
            # 测到的就不是"缺字段"而是"malformed request"，两者是不同的路径。
            files=[("placeholder", ("x.txt", b"x", "text/plain"))],
        )

        assert resp.status_code == 400, (
            f"缺少 productImg 应返回 400，实际 HTTP {resp.status_code}：{resp.text[:200]}"
        )
        records = admin.product.page({"productName": name}).json()["data"]["records"]
        assert all(r["productName"] != name for r in records), "请求被拒却仍然创建了产品"

    @allure.story("新增土地缺少任一文件：400")
    @pytest.mark.p0
    def test_land_create_requires_both_file_parts(self, admin):
        land = json.dumps({
            "landName": f"缺文件土地-{uuid.uuid4().hex[:8]}",
            "landType": 1, "price": 1.0, "status": 1, "area": 1.0,
        }, ensure_ascii=False)

        only_doc = admin.client.post(
            "/land",
            data={"land": land},
            files=[("landFiles", ("land.txt", b"x", "text/plain"))],
        )
        only_img = admin.client.post(
            "/land",
            data={"land": land},
            files=[("imageFiles", ("land.png", TINY_PNG, "image/png"))],
        )

        assert only_doc.status_code == 400, (
            f"缺少 imageFiles 应返回 400，实际 {only_doc.status_code}：{only_doc.text[:200]}"
        )
        assert only_img.status_code == 400, (
            f"缺少 landFiles 应返回 400，实际 {only_img.status_code}：{only_img.text[:200]}"
        )


@allure.feature("上传")
class TestUploadedFilesServed:
    @allure.story("产品图片上传后可通过静态地址取回")
    @pytest.mark.p0
    def test_product_image_is_served(self, anon, product_order_sandbox):
        box = product_order_sandbox(stock=1)
        detail = anon.product.get_by_id(box.target_id).json()["data"]

        img = detail["img"]
        assert img.startswith("product_"), f"图片应被重命名为 product_ 前缀，实际 {img!r}"

        fetched = anon.client.get(f"/resource/productFile/{img}")
        assert fetched.status_code == 200, (
            f"上传的图片取不到（HTTP {fetched.status_code}），前端会显示破图"
        )
        assert fetched.content == TINY_PNG, "取回的文件字节与上传内容不一致"

    @allure.story("产品换图：旧图被删除、新图可访问")
    @pytest.mark.p0
    def test_product_image_replacement(self, anon, product_order_sandbox):
        box = product_order_sandbox(stock=1)
        old_img = anon.product.get_by_id(box.target_id).json()["data"]["img"]

        # 必须带上旧 img：后端用它定位并删除旧文件，这是接口既有契约
        updated = box.admin.product.update(
            {"id": box.target_id, "img": old_img}, image=TINY_PNG
        )
        assert updated.json()["code"] == 10003, f"换图失败：{updated.text[:300]}"

        new_img = anon.product.get_by_id(box.target_id).json()["data"]["img"]
        assert new_img and new_img != old_img, "换图后 img 字段没有变化"
        assert anon.client.get(f"/resource/productFile/{new_img}").status_code == 200
        assert anon.client.get(f"/resource/productFile/{old_img}").status_code == 404, (
            "旧图文件仍然可访问，说明换图没有清理旧文件"
        )

    @allure.story("土地资料压缩包与图片上传后均可取回")
    @pytest.mark.p0
    def test_land_files_are_served(self, anon, land_order_sandbox):
        box = land_order_sandbox()
        detail = anon.land.get_by_id(box.target_id).json()["data"]

        images = detail["imageFiles"]
        assert images, "新增土地后详情里没有图片记录，前台土地卡片会空白"
        image_path = images[0]["path"]
        assert image_path.startswith(f"Land_{box.target_id}/Images/"), (
            f"图片相对路径不符合约定：{image_path!r}"
        )
        image_resp = anon.client.get(f"/resource/landFile/{image_path}")
        assert image_resp.status_code == 200 and image_resp.content == TINY_PNG

        land_file = detail["landFiles"]
        assert land_file and land_file["path"].endswith(".zip"), (
            f"资料应被打包成 zip，实际 {land_file!r}"
        )
        zip_resp = anon.client.get(f"/resource/landFile/{land_file['path']}")
        assert zip_resp.status_code == 200, "资料压缩包取不到"
        assert zip_resp.content[:2] == b"PK", "取回的资料不是合法 zip"


@allure.feature("导出")
class TestOrderExport:
    @allure.story("产品订单导出为 xlsx")
    @pytest.mark.p0
    def test_product_order_export_is_xlsx(self, admin):
        resp = admin.order.download({"num": 1})

        assert resp.status_code == 200, f"导出失败：HTTP {resp.status_code} {resp.text[:200]}"
        assert "attachment" in resp.headers.get("Content-Disposition", ""), (
            f"缺少附件下载头：{dict(resp.headers)}"
        )
        assert "订单ID" in _xlsx_text(resp.content), "导出的表格里找不到表头"

    @allure.story("用地订单导出为 xlsx")
    @pytest.mark.p1
    def test_land_order_export_is_xlsx(self, admin):
        resp = admin.order.download({"num": -1})

        assert resp.status_code == 200, f"导出失败：HTTP {resp.status_code} {resp.text[:200]}"
        assert "订单ID" in _xlsx_text(resp.content), "导出的表格里找不到表头"

    @allure.story("筛选结果为空时仍返回合法 xlsx（只有表头）")
    @pytest.mark.p1
    def test_export_with_no_match_still_returns_xlsx(self, admin):
        resp = admin.order.download({"num": 1, "id": 99_999_999})

        assert resp.status_code == 200
        assert "订单ID" in _xlsx_text(resp.content), (
            "空结果导出应仍是一张只有表头的表，而不是空响应"
        )
