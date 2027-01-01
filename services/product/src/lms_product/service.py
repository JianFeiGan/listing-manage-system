from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import Request
from lms_shared.config import BaseServiceSettings
from lms_shared.db import create_engine, create_session_factory, set_tenant
from lms_shared.errors import AppError, ConflictError, NotFoundError
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.datastructures import State

from lms_product.models import (
    Attribute,
    Category,
    ChannelMapping,
    DevelopmentProject,
    DevelopmentTask,
    ProductImage,
    ReviewRecord,
    Sample,
    Sku,
    Spu,
    SpuImportRecord,
)
from lms_product.schemas import SpuImportItem


class CategoryPathTooLongError(AppError):
    """类目完整路径超过 category.path 列 varchar(500) 上限。"""

    code = "CATEGORY_PATH_TOO_LONG"
    status_code = 422


def _session_factory_for(state: State) -> async_sessionmaker[AsyncSession]:
    factory: async_sessionmaker[AsyncSession] | None = getattr(state, "session_factory", None)
    if factory is None:
        settings = BaseServiceSettings()  # type: ignore[call-arg]
        engine = create_engine(settings.database_url)
        state.engine = engine
        factory = create_session_factory(engine)
        state.session_factory = factory
    return factory


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    factory = _session_factory_for(request.app.state)
    async with factory() as session:
        yield session


async def _ensure_category_exists(
    session: AsyncSession, *, tenant_id: UUID, category_id: UUID
) -> None:
    """类目不存在（含跨租户）时抛 404。"""
    exists = (
        await session.execute(
            select(Category.id).where(
                Category.tenant_id == tenant_id, Category.id == category_id
            )
        )
    ).scalar_one_or_none()
    if exists is None:
        raise NotFoundError("类目不存在")


async def create_category(
    session: AsyncSession, *, tenant_id: UUID, name: str, parent_id: UUID | None
) -> Category:
    """创建类目：根节点 path 即 name，子节点 path 为 父 path/name。"""
    path = name
    if parent_id is not None:
        parent = (
            await session.execute(
                select(Category).where(
                    Category.tenant_id == tenant_id, Category.id == parent_id
                )
            )
        ).scalar_one_or_none()
        if parent is None:
            raise NotFoundError("父类目不存在")
        path = f"{parent.path}/{name}"
    if len(path) > 500:
        # 与 category.path varchar(500) 列宽一致，超限在落库前拒绝为 422
        raise CategoryPathTooLongError("类目路径长度超过 500 字符限制")
    category = Category(tenant_id=tenant_id, name=name, parent_id=parent_id, path=path)
    session.add(category)
    await session.commit()
    return category


async def list_categories(session: AsyncSession, *, tenant_id: UUID) -> list[Category]:
    rows = (
        await session.execute(
            select(Category)
            .where(Category.tenant_id == tenant_id)
            .order_by(Category.path.asc(), Category.id.asc())
        )
    ).scalars().all()
    return list(rows)


async def create_attribute(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    category_id: UUID,
    name: str,
    attr_type: str,
    required: bool,
) -> Attribute:
    await _ensure_category_exists(session, tenant_id=tenant_id, category_id=category_id)
    attribute = Attribute(
        tenant_id=tenant_id,
        category_id=category_id,
        name=name,
        type=attr_type,
        required=required,
    )
    session.add(attribute)
    await session.commit()
    return attribute


async def list_attributes(
    session: AsyncSession, *, tenant_id: UUID, category_id: UUID
) -> list[Attribute]:
    await _ensure_category_exists(session, tenant_id=tenant_id, category_id=category_id)
    rows = (
        await session.execute(
            select(Attribute)
            .where(Attribute.tenant_id == tenant_id, Attribute.category_id == category_id)
            .order_by(Attribute.created_at.asc(), Attribute.id.asc())
        )
    ).scalars().all()
    return list(rows)


# 产品开发项目状态机：action -> {当前状态: 目标状态}
_PROJECT_TRANSITIONS: dict[str, dict[str, str]] = {
    "start": {"draft": "in_progress"},
    "submit_review": {"in_progress": "review"},
    "approve": {"review": "approved"},
    "reject": {"review": "rejected"},
    "cancel": {"draft": "cancelled", "in_progress": "cancelled", "review": "cancelled"},
    "convert": {"approved": "converted"},
}

# 已转化 / 已取消的项目不可再编辑基础字段
_PROJECT_EDIT_LOCKED_STATUSES = {"converted", "cancelled"}


async def create_development_project(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    name: str,
    target_market: str | None,
    target_platform: str | None,
    target_cost: Decimal | None,
    target_price: Decimal | None,
    owner_id: UUID | None,
) -> DevelopmentProject:
    project = DevelopmentProject(
        tenant_id=tenant_id,
        name=name,
        target_market=target_market,
        target_platform=target_platform,
        target_cost=target_cost,
        target_price=target_price,
        owner_id=owner_id,
    )
    session.add(project)
    await session.commit()
    return project


async def list_development_projects(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    page: int,
    page_size: int,
    keyword: str | None = None,
    status: str | None = None,
) -> tuple[list[DevelopmentProject], int]:
    conditions: list[Any] = [DevelopmentProject.tenant_id == tenant_id]
    if keyword:
        conditions.append(DevelopmentProject.name.ilike(f"%{keyword}%"))
    if status:
        conditions.append(DevelopmentProject.status == status)
    total = (
        await session.execute(
            select(func.count()).select_from(DevelopmentProject).where(*conditions)
        )
    ).scalar_one()
    rows = list(
        (
            await session.execute(
                select(DevelopmentProject)
                .where(*conditions)
                .order_by(DevelopmentProject.created_at.desc(), DevelopmentProject.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    return rows, int(total)


async def get_development_project(
    session: AsyncSession, *, tenant_id: UUID, project_id: UUID
) -> DevelopmentProject:
    project = (
        await session.execute(
            select(DevelopmentProject).where(
                DevelopmentProject.tenant_id == tenant_id,
                DevelopmentProject.id == project_id,
            )
        )
    ).scalar_one_or_none()
    if project is None:
        raise NotFoundError("开发项目不存在")
    return project


async def update_development_project(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    project_id: UUID,
    changes: dict[str, Any],
) -> DevelopmentProject:
    project = await get_development_project(
        session, tenant_id=tenant_id, project_id=project_id
    )
    if project.status in _PROJECT_EDIT_LOCKED_STATUSES:
        raise ConflictError(f"项目状态为 {project.status}，不可修改")
    for field, value in changes.items():
        setattr(project, field, value)
    await session.commit()
    return project


async def transition_development_project(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    project_id: UUID,
    actor_id: UUID,
    action: str,
    comment: str | None,
    spu_code: str | None,
    spu_name: str | None,
    sku_codes: list[str] | None,
) -> tuple[DevelopmentProject, UUID | None, list[UUID] | None]:
    """按状态机流转开发项目；convert 时同事务创建 draft SPU 与 SKU。"""
    project = await get_development_project(
        session, tenant_id=tenant_id, project_id=project_id
    )
    target_status = _PROJECT_TRANSITIONS[action].get(project.status)
    if target_status is None:
        raise ConflictError(f"非法状态流转: {project.status} 不能执行 {action}")

    if action in {"approve", "reject"}:
        session.add(
            ReviewRecord(
                tenant_id=tenant_id,
                project_id=project.id,
                reviewer_id=actor_id,
                decision=target_status,
                comment=comment,
            )
        )

    if action == "convert":
        # API 层 Pydantic 校验保证 convert 必填字段存在，此处仅做类型收窄
        if not spu_code or not spu_name or not sku_codes:
            raise ValueError("convert 需要 spu_code、spu_name 与至少一个 sku_code")
        spu = Spu(tenant_id=tenant_id, code=spu_code, name=spu_name, status="draft")
        session.add(spu)
        try:
            await session.flush()
            skus = [
                Sku(tenant_id=tenant_id, spu_id=spu.id, code=code, status="draft")
                for code in sku_codes
            ]
            session.add_all(skus)
            project.status = target_status
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            raise ConflictError("spu_code 或 sku_code 已存在") from exc
        return project, spu.id, [sku.id for sku in skus]

    project.status = target_status
    await session.commit()
    return project, None, None


async def list_review_records(
    session: AsyncSession, *, tenant_id: UUID, project_id: UUID
) -> list[ReviewRecord]:
    # 项目不存在或属于其他租户时返回 404
    await get_development_project(session, tenant_id=tenant_id, project_id=project_id)
    rows = (
        await session.execute(
            select(ReviewRecord)
            .where(
                ReviewRecord.tenant_id == tenant_id,
                ReviewRecord.project_id == project_id,
            )
            .order_by(ReviewRecord.created_at.asc(), ReviewRecord.id.asc())
        )
    ).scalars().all()
    return list(rows)


async def create_development_task(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    project_id: UUID,
    title: str,
    assignee_id: UUID | None,
    due_at: datetime | None,
) -> DevelopmentTask:
    # 项目不存在或属于其他租户时返回 404
    await get_development_project(session, tenant_id=tenant_id, project_id=project_id)
    task = DevelopmentTask(
        tenant_id=tenant_id,
        project_id=project_id,
        title=title,
        assignee_id=assignee_id,
        due_at=due_at,
    )
    session.add(task)
    await session.commit()
    return task


async def list_development_tasks(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    page: int,
    page_size: int,
    project_id: UUID | None = None,
) -> tuple[list[DevelopmentTask], int]:
    conditions: list[Any] = [DevelopmentTask.tenant_id == tenant_id]
    if project_id is not None:
        conditions.append(DevelopmentTask.project_id == project_id)
    total = (
        await session.execute(
            select(func.count()).select_from(DevelopmentTask).where(*conditions)
        )
    ).scalar_one()
    rows = list(
        (
            await session.execute(
                select(DevelopmentTask)
                .where(*conditions)
                .order_by(DevelopmentTask.created_at.desc(), DevelopmentTask.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    return rows, int(total)


async def update_development_task(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    task_id: UUID,
    changes: dict[str, Any],
) -> DevelopmentTask:
    task = (
        await session.execute(
            select(DevelopmentTask).where(
                DevelopmentTask.tenant_id == tenant_id, DevelopmentTask.id == task_id
            )
        )
    ).scalar_one_or_none()
    if task is None:
        raise NotFoundError("开发任务不存在")
    for field, value in changes.items():
        setattr(task, field, value)
    await session.commit()
    return task


async def create_sample(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    project_id: UUID,
    stage: str,
    result: str | None,
) -> Sample:
    # 项目不存在或属于其他租户时返回 404
    await get_development_project(session, tenant_id=tenant_id, project_id=project_id)
    sample = Sample(
        tenant_id=tenant_id, project_id=project_id, stage=stage, result=result
    )
    session.add(sample)
    await session.commit()
    return sample


async def list_samples(
    session: AsyncSession, *, tenant_id: UUID, project_id: UUID
) -> list[Sample]:
    # 项目不存在或属于其他租户时返回 404
    await get_development_project(session, tenant_id=tenant_id, project_id=project_id)
    rows = (
        await session.execute(
            select(Sample)
            .where(Sample.tenant_id == tenant_id, Sample.project_id == project_id)
            .order_by(Sample.created_at.asc(), Sample.id.asc())
        )
    ).scalars().all()
    return list(rows)


async def update_sample(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    sample_id: UUID,
    changes: dict[str, Any],
) -> Sample:
    sample = (
        await session.execute(
            select(Sample).where(Sample.tenant_id == tenant_id, Sample.id == sample_id)
        )
    ).scalar_one_or_none()
    if sample is None:
        raise NotFoundError("样品不存在")
    for field, value in changes.items():
        setattr(sample, field, value)
    await session.commit()
    return sample


async def get_spu(session: AsyncSession, *, tenant_id: UUID, spu_id: UUID) -> Spu:
    spu = (
        await session.execute(
            select(Spu).where(Spu.tenant_id == tenant_id, Spu.id == spu_id)
        )
    ).scalar_one_or_none()
    if spu is None:
        raise NotFoundError("SPU 不存在")
    return spu


async def create_spu(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    code: str,
    name: str,
    category_id: UUID | None,
    i18n: dict[str, Any] | None = None,
    cost_price: Decimal | None = None,
    sale_price: Decimal | None = None,
    currency: str = "CNY",
) -> Spu:
    if category_id is not None:
        await _ensure_category_exists(session, tenant_id=tenant_id, category_id=category_id)
    spu = Spu(
        tenant_id=tenant_id,
        code=code,
        name=name,
        category_id=category_id,
        i18n=i18n or {},
        cost_price=cost_price,
        sale_price=sale_price,
        currency=currency,
    )
    session.add(spu)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("SPU code 已存在") from exc
    return spu


def _spu_conditions(
    *, tenant_id: UUID, keyword: str | None, status: str | None
) -> list[Any]:
    """列表与导出共用的 SPU 过滤条件。"""
    conditions: list[Any] = [Spu.tenant_id == tenant_id]
    if keyword:
        conditions.append(
            or_(Spu.code.ilike(f"%{keyword}%"), Spu.name.ilike(f"%{keyword}%"))
        )
    if status:
        conditions.append(Spu.status == status)
    return conditions


async def list_spus(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    page: int,
    page_size: int,
    keyword: str | None = None,
    status: str | None = None,
) -> tuple[list[Spu], int]:
    conditions = _spu_conditions(tenant_id=tenant_id, keyword=keyword, status=status)
    total = (
        await session.execute(select(func.count()).select_from(Spu).where(*conditions))
    ).scalar_one()
    rows = list(
        (
            await session.execute(
                select(Spu)
                .where(*conditions)
                .order_by(Spu.created_at.desc(), Spu.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    return rows, int(total)


async def export_spus(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    keyword: str | None = None,
    status: str | None = None,
) -> list[Spu]:
    """导出用：返回符合筛选条件的全部 SPU（不分页）。"""
    conditions = _spu_conditions(tenant_id=tenant_id, keyword=keyword, status=status)
    rows = (
        await session.execute(
            select(Spu)
            .where(*conditions)
            .order_by(Spu.created_at.desc(), Spu.id.desc())
        )
    ).scalars().all()
    return list(rows)


async def _find_import_record(
    session: AsyncSession, *, tenant_id: UUID, import_key: str
) -> SpuImportRecord | None:
    record: SpuImportRecord | None = (
        await session.execute(
            select(SpuImportRecord).where(
                SpuImportRecord.tenant_id == tenant_id,
                SpuImportRecord.import_key == import_key,
            )
        )
    ).scalar_one_or_none()
    return record


async def _validate_import_item(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    item: SpuImportItem,
    created_codes: set[str],
) -> str | None:
    """校验单行导入项，返回失败原因；合法返回 None。"""
    if not item.code.strip():
        return "code 不能为空"
    if item.code in created_codes:
        return "code 在批次内重复"
    exists = (
        await session.execute(
            select(Spu.id).where(Spu.tenant_id == tenant_id, Spu.code == item.code)
        )
    ).scalar_one_or_none()
    if exists is not None:
        return "SPU code 已存在"
    if item.category_id is not None:
        category_exists = (
            await session.execute(
                select(Category.id).where(
                    Category.tenant_id == tenant_id, Category.id == item.category_id
                )
            )
        ).scalar_one_or_none()
        if category_exists is None:
            return "类目不存在"
    sku_codes: set[str] = set()
    for sku in item.skus:
        if not sku.code.strip():
            return "SKU code 不能为空"
        if sku.code in sku_codes:
            return "SKU code 重复"
        sku_codes.add(sku.code)
    return None


async def import_spus(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    import_key: str,
    items: list[SpuImportItem],
) -> SpuImportRecord:
    """批量导入 SPU/SKU：幂等键复用已有结果，逐行 SAVEPOINT 隔离并显形失败行。"""
    existing = await _find_import_record(session, tenant_id=tenant_id, import_key=import_key)
    if existing is not None:
        return existing

    failures: list[dict[str, Any]] = []
    succeeded = 0
    created_codes: set[str] = set()
    for row, item in enumerate(items, start=1):
        reason = await _validate_import_item(
            session, tenant_id=tenant_id, item=item, created_codes=created_codes
        )
        if reason is not None:
            failures.append({"row": row, "code": item.code, "reason": reason})
            continue
        try:
            async with session.begin_nested():
                spu = Spu(
                    tenant_id=tenant_id,
                    code=item.code,
                    name=item.name,
                    category_id=item.category_id,
                    status=item.status,
                    i18n=item.i18n,
                    cost_price=item.cost_price,
                    sale_price=item.sale_price,
                    currency=item.currency,
                )
                session.add(spu)
                await session.flush()
                session.add_all(
                    [
                        Sku(
                            tenant_id=tenant_id,
                            spu_id=spu.id,
                            code=sku.code,
                            barcode=sku.barcode,
                            spec=sku.spec,
                            cost_price=sku.cost_price,
                            sale_price=sku.sale_price,
                        )
                        for sku in item.skus
                    ]
                )
                await session.flush()
        except IntegrityError:
            failures.append({"row": row, "code": item.code, "reason": "数据冲突"})
            continue
        created_codes.add(item.code)
        succeeded += 1

    record = SpuImportRecord(
        tenant_id=tenant_id,
        import_key=import_key,
        total=len(items),
        succeeded=succeeded,
        failed=len(failures),
        failures=failures,
    )
    session.add(record)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        # rollback 结束事务会清空事务级 app.tenant_id：重设租户上下文后回查并发已存记录
        await set_tenant(session, tenant_id)
        existing = await _find_import_record(
            session, tenant_id=tenant_id, import_key=import_key
        )
        if existing is not None:
            return existing
        raise ConflictError("导入记录冲突") from exc
    return record


async def update_spu(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    spu_id: UUID,
    changes: dict[str, Any],
) -> Spu:
    spu = await get_spu(session, tenant_id=tenant_id, spu_id=spu_id)
    category_id = changes.get("category_id")
    if category_id is not None:
        await _ensure_category_exists(session, tenant_id=tenant_id, category_id=category_id)
    for field, value in changes.items():
        setattr(spu, field, value)
    await session.commit()
    return spu


async def create_sku(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    spu_id: UUID,
    code: str,
    barcode: str | None,
    spec: dict[str, Any],
    cost_price: Decimal | None = None,
    sale_price: Decimal | None = None,
    currency: str | None = None,
) -> Sku:
    await get_spu(session, tenant_id=tenant_id, spu_id=spu_id)
    sku = Sku(
        tenant_id=tenant_id,
        spu_id=spu_id,
        code=code,
        barcode=barcode,
        spec=spec,
        cost_price=cost_price,
        sale_price=sale_price,
        currency=currency,
    )
    session.add(sku)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("SKU code 已存在") from exc
    return sku


async def list_skus(session: AsyncSession, *, tenant_id: UUID, spu_id: UUID) -> list[Sku]:
    await get_spu(session, tenant_id=tenant_id, spu_id=spu_id)
    rows = (
        await session.execute(
            select(Sku)
            .where(Sku.tenant_id == tenant_id, Sku.spu_id == spu_id)
            .order_by(Sku.created_at.asc(), Sku.id.asc())
        )
    ).scalars().all()
    return list(rows)


async def update_sku(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    sku_id: UUID,
    changes: dict[str, Any],
) -> Sku:
    sku = (
        await session.execute(
            select(Sku).where(Sku.tenant_id == tenant_id, Sku.id == sku_id)
        )
    ).scalar_one_or_none()
    if sku is None:
        raise NotFoundError("SKU 不存在")
    for field, value in changes.items():
        setattr(sku, field, value)
    await session.commit()
    return sku


async def create_product_image(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    spu_id: UUID,
    url: str,
    kind: str,
    sort: int,
) -> ProductImage:
    await get_spu(session, tenant_id=tenant_id, spu_id=spu_id)
    image = ProductImage(
        tenant_id=tenant_id, spu_id=spu_id, url=url, kind=kind, sort=sort
    )
    session.add(image)
    await session.commit()
    return image


async def list_product_images(
    session: AsyncSession, *, tenant_id: UUID, spu_id: UUID
) -> list[ProductImage]:
    await get_spu(session, tenant_id=tenant_id, spu_id=spu_id)
    rows = (
        await session.execute(
            select(ProductImage)
            .where(ProductImage.tenant_id == tenant_id, ProductImage.spu_id == spu_id)
            .order_by(
                ProductImage.sort.asc(), ProductImage.created_at.asc(), ProductImage.id.asc()
            )
        )
    ).scalars().all()
    return list(rows)


async def create_channel_mapping(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    spu_id: UUID,
    platform: str,
    channel_fields: dict[str, Any],
) -> ChannelMapping:
    await get_spu(session, tenant_id=tenant_id, spu_id=spu_id)
    mapping = ChannelMapping(
        tenant_id=tenant_id,
        spu_id=spu_id,
        platform=platform,
        channel_fields=channel_fields,
    )
    session.add(mapping)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ConflictError("该平台渠道映射已存在") from exc
    return mapping


async def list_channel_mappings(
    session: AsyncSession, *, tenant_id: UUID, spu_id: UUID | None = None
) -> list[ChannelMapping]:
    conditions: list[Any] = [ChannelMapping.tenant_id == tenant_id]
    if spu_id is not None:
        conditions.append(ChannelMapping.spu_id == spu_id)
    rows = (
        await session.execute(
            select(ChannelMapping)
            .where(*conditions)
            .order_by(ChannelMapping.created_at.asc(), ChannelMapping.id.asc())
        )
    ).scalars().all()
    return list(rows)


async def update_channel_mapping(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    mapping_id: UUID,
    channel_fields: dict[str, Any],
) -> ChannelMapping:
    mapping = (
        await session.execute(
            select(ChannelMapping).where(
                ChannelMapping.tenant_id == tenant_id, ChannelMapping.id == mapping_id
            )
        )
    ).scalar_one_or_none()
    if mapping is None:
        raise NotFoundError("渠道映射不存在")
    mapping.channel_fields = channel_fields
    await session.commit()
    return mapping
