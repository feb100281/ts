from django.db import models
from corporate.models import Countries


class ProductGroup(models.Model):
    name = models.CharField(max_length=250, unique=True, verbose_name="Группа")
    description = models.TextField(null=True, blank=True, help_text="Описание группы")

    class Meta:
        verbose_name = "Группа"
        verbose_name_plural = "Группы товаров"

    def __str__(self):
        return self.name


class Category(models.Model):
    group = models.ForeignKey(
        ProductGroup,
        on_delete=models.PROTECT,
        related_name="categories",
        verbose_name="Группа",
        blank=True,
        null=True,
    )
    name = models.CharField(max_length=250, verbose_name="Категория")
    description = models.TextField(
        null=True, blank=True, help_text="Описание категории"
    )

    class Meta:
        verbose_name = "Категория"
        verbose_name_plural = "Категории"
        constraints = [
            models.UniqueConstraint(
                fields=["group", "name"],
                name="uniq_category_in_group",
            )
        ]

    def __str__(self):
        return f"{self.group.name} → {self.name}" if self.group else self.name


class Brand(models.Model):
    name = models.CharField(max_length=250, unique=True, verbose_name="Бренд")
    description = models.TextField(null=True, blank=True, help_text="Описание бренда")

    class Meta:
        verbose_name = "Бренд"
        verbose_name_plural = "Бренды"

    def __str__(self):
        return self.name


class SellerSKU(models.Model):

    seller_article = models.CharField(
        max_length=64, unique=True, db_index=True, verbose_name="Артикул продавца"
    )

    class Meta:
        verbose_name = "Артикул продавца"
        verbose_name_plural = "Артикулы продавца"

    def __str__(self):
        return self.seller_article


class Barcode(models.Model):

    barcode = models.CharField(
        max_length=32, unique=True, db_index=True, verbose_name="Баркод"
    )

    class Meta:
        verbose_name = "Баркод"
        verbose_name_plural = "Баркоды"

    def __str__(self):
        return self.barcode


class Size(models.Model):

    size = models.CharField(
        max_length=32, unique=True, db_index=True, verbose_name="Размер"
    )

    class Meta:
        verbose_name = "Размер"
        verbose_name_plural = "Размеры"

    def __str__(self):
        return self.size


class Product(models.Model):
    wb_article = models.CharField(
        max_length=64, unique=True, db_index=True, verbose_name="Артикул WB"
    )

    categories = models.ManyToManyField(
        "Category",
        related_name="products",
        blank=True,
        verbose_name="Категории",
    )

    brands = models.ManyToManyField(
        "Brand",
        related_name="products",
        blank=True,
        verbose_name="Бренды",
    )

    barcodes = models.ManyToManyField(
        "Barcode",
        related_name="products",
        blank=True,
        verbose_name="Баркод",
    )

    sizes = models.ManyToManyField(
        "Size",
        related_name="products",
        blank=True,
        verbose_name="Размер",
    )

    sellersku = models.ManyToManyField(
        "SellerSku",
        related_name="products",
        blank=True,
        verbose_name="Размер",
    )

    class Meta:
        verbose_name = "Товар (WB)"
        verbose_name_plural = "Товары (WB)"

    def __str__(self):
        return self.wb_article

    @property
    def imt_name(self):
        try:
            return self.wb_data.data.get("imt_name")
        except Exception:
            return None


class ProductData(models.Model):
    wb_article = models.OneToOneField(  # <— тут логичнее OneToOne
        "Product",
        on_delete=models.CASCADE,
        related_name="wb_data",
        db_index=True,
    )
    data = models.JSONField(null=True, blank=True)
    basket = models.CharField(
        max_length=5, null=True, blank=True, db_index=True
    )  # "12"
    fetched_at = models.DateTimeField(null=True, blank=True)
    status = models.SmallIntegerField(
        default=0, db_index=True
    )  # 0=new,1=basket,2=json,-1=error
    error = models.TextField(null=True, blank=True)

    class Meta:
        verbose_name = "Данные продуктов"
        verbose_name_plural = "Данные продуктов"

    def __str__(self):
        return str(self.wb_article)


# -------------------------------
# WB документы
# --------------------------------


class WBDocument(models.Model):

    id = models.BigIntegerField(primary_key=True)
    service_name = models.CharField(
        max_length=255, null=True, blank=True, verbose_name="Имя файла"
    )

    category = models.CharField(
        max_length=255, blank=True, null=True, verbose_name="Тип документа"
    )
    name = models.CharField(
        max_length=255, null=True, blank=True, verbose_name="Наименование"
    )

    creation_time = models.DateTimeField(
        null=True, blank=True, verbose_name="Дата создания"
    )

    # вместо JSONField: строка, например "xml" или "zip" или "xml,zip"
    extensions = models.CharField(
        max_length=255, blank=True, null=True, verbose_name="Тип файла"
    )

    viewed = models.BooleanField(default=False, verbose_name="Просмотрено")

    fetched_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        managed = False
        db_table = '"wb_raw"."wb_documents"'
        verbose_name = "Документ WB"
        verbose_name_plural = "Документы WB"

    def __str__(self) -> str:
        return f"{self.category}: {self.name}"


# -------------------------------
# WB модели - это из парсера WB
# --------------------------------


class NMs(models.Model):
    nm_id = models.BigIntegerField("Артикул WB", primary_key=True)
    name = models.CharField("Наименование", max_length=250, null=True, blank=True)
    subject = models.BigIntegerField("Категория", null=True, blank=True)
    vat = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        verbose_name="Ставка НДС из карточки",
        null=True,
        blank=True,
    )

    class Meta:
        verbose_name = "Номенлатура WB_"
        verbose_name_plural = "Номенлатуры WB_"

    def __str__(self):
        return f"({str(self.nm_id)} {self.name})"


""""
with prefetch as (
SELECT DISTINCT
    (payload_raw ->> 'nmID')::bigint      AS nm_id,
    (payload_raw ->> 'subjectID')::bigint AS subject_id,
    payload_raw ->> 'title'         AS name,
	(
        SELECT (elem -> 'value' ->> 0)::int
        FROM jsonb_array_elements(payload_raw -> 'characteristics') AS elem
        WHERE elem ->> 'name' = 'Ставка НДС'
        LIMIT 1
    ) AS vat_rate
FROM wb_raw.raw_cards
)
INSERT INTO public.sales_nms (nm_id, name, subject, vat)
SELECT
    nm_id,
    name,
    subject_id,
    vat_rate
FROM prefetch
ON CONFLICT (nm_id) DO UPDATE
SET
    name = EXCLUDED.name,
    subject = EXCLUDED.subject,
    vat = EXCLUDED.vat;


"""


class MVSalesProductData(models.Model):
    wb_article_id = models.BigIntegerField(primary_key=True)
    status = models.SmallIntegerField(verbose_name="статус", null=True)
    basket = models.TextField(null=True, verbose_name="Корзина WB")
    fetched_at = models.DateTimeField(null=True, verbose_name="Дата загрузки")
    nm_id = models.TextField(null=True, verbose_name="nm_id")
    imt_id = models.TextField(null=True, verbose_name="WB Артикль")
    imt_name = models.TextField(null=True, verbose_name="Наименование")
    slug = models.TextField(null=True, verbose_name="slug")
    vendor_code = models.TextField(null=True, verbose_name="Код поставщика")
    subj_name = models.TextField(null=True, verbose_name="Категория")
    subj_root_name = models.TextField(null=True, verbose_name="Группа")
    subject_id = models.TextField(null=True, verbose_name="subject_id")
    subject_root_id = models.TextField(null=True, verbose_name="subject_root_id")
    brand_name = models.TextField(null=True, verbose_name="Бренд")
    supplier_id = models.TextField(null=True, verbose_name="supplier_id")
    photo_count = models.SmallIntegerField(null=True, verbose_name="Количество фото")
    nm_colors_names = models.TextField(null=True, verbose_name="Цвета")
    create_date = models.DateTimeField(null=True, verbose_name="Дата создания")
    update_date = models.DateTimeField(null=True, verbose_name="Дата обновления")
    contents = models.TextField(null=True, verbose_name="Кр описание")
    description = models.TextField(null=True, verbose_name="Описание")
    composition = models.TextField(null=True, verbose_name="Состав")
    country = models.TextField(null=True, verbose_name="Страна производитель")
    sex = models.TextField(null=True, verbose_name="Пол")
    kit = models.TextField(null=True, verbose_name="Комплект")

    class Meta:
        managed = False
        db_table = "mv_sales_productdata"
        verbose_name = "Номенклатура WB"
        verbose_name_plural = "Номенклатуры WB"

    def __str__(self):
        return f"{self.imt_name} ({self.imt_id})"


class Warehouse(models.Model):
    name = models.CharField(max_length=250, verbose_name="Наименование")

    class Meta:
        verbose_name = "Склад"
        verbose_name_plural = "Склады"

    def __str__(self):
        return str(self.name)


class Order(models.Model):
    code = models.CharField(max_length=250, verbose_name="Код заказа")

    class Meta:
        verbose_name = "Код заказа"
        verbose_name_plural = "Коды заказа"

    def __str__(self):
        return str(self.code)


class SalesData(models.Model):
    created_date = models.DateTimeField(verbose_name="Дата создания")
    sale_date = models.DateTimeField(verbose_name="Дата продажи")
    product = models.ForeignKey(
        Product, on_delete=models.PROTECT, verbose_name="WB Артикль"
    )
    barcode = models.ForeignKey(
        Barcode, on_delete=models.PROTECT, verbose_name="Баркод", null=True, blank=True
    )
    brand = models.ForeignKey(
        Brand, on_delete=models.PROTECT, verbose_name="Бренд", null=True, blank=True
    )
    size = models.ForeignKey(
        Size, on_delete=models.PROTECT, verbose_name="Размер", null=True, blank=True
    )
    country = models.ForeignKey(
        Countries,
        on_delete=models.PROTECT,
        verbose_name="Размер",
        null=True,
        blank=True,
    )
    order = models.ForeignKey(
        Order,
        on_delete=models.PROTECT,
        verbose_name="Код заказа",
        null=True,
        blank=True,
    )
    warehouse = models.ForeignKey(
        Warehouse, on_delete=models.PROTECT, verbose_name="Склад", null=True, blank=True
    )
    amount_dt = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name="dt Выручка"
    )
    amount_cr = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name="cr Выручка"
    )
    quant_dt = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name="dt Количество"
    )
    quant_cr = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name="cr Количество"
    )
    dt = models.DecimalField(max_digits=12, decimal_places=2, verbose_name="Дт")
    cr = models.DecimalField(max_digits=12, decimal_places=2, verbose_name="Кр")
    transaction_type = models.CharField(max_length=50, verbose_name="Тип транскации")

    class Meta:
        verbose_name = "Данные продаж"
        verbose_name_plural = "Данные продаж"

    def __str__(self):
        return f"{self.sale_date} - {self.product} {(self.dt - self.cr):,.2f}"


# -------------------------------
# MV модели
# --------------------------------

# Дневные продажи


class MVSalesDaily(models.Model):
    date = models.DateField(primary_key=True, verbose_name="Дата")
    amount = models.DecimalField(
        max_digits=10, decimal_places=2, verbose_name="Оборот", null=True, blank=True
    )
    revenue = models.DecimalField(
        max_digits=10, decimal_places=2, verbose_name="Выручка", null=True, blank=True
    )
    comission = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        verbose_name="Проц. комисии",
        null=True,
        blank=True,
    )
    quant = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        verbose_name="Количество",
        null=True,
        blank=True,
    )
    sales = models.DecimalField(
        max_digits=10, decimal_places=2, verbose_name="Продажи", null=True, blank=True
    )
    rtr = models.DecimalField(
        max_digits=10, decimal_places=2, verbose_name="Возвраты", null=True, blank=True
    )
    rtr_ratio = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        verbose_name="К возвратов",
        null=True,
        blank=True,
    )

    class Meta:
        managed = False
        db_table = "mv_sales_daily"
        verbose_name = "Дневные продажи"
        verbose_name_plural = "Дневные продажи"

    def __str__(self):
        return self.date.strftime("%d %b-%Y")


class MVDataMartProduct(models.Model):
    product_id = models.BigIntegerField(primary_key=True)
    imt_name = models.CharField(max_length=300, verbose_name="Наименование")
    nm_id = models.CharField(max_length=300, verbose_name="Артикль WB")
    brand_name = models.CharField(max_length=300, verbose_name="Бренд")
    subj_root_name = models.CharField(max_length=300, verbose_name="Группа")
    subj_name = models.CharField(max_length=300, verbose_name="Категория")
    total_revenue = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name="Вычка всего"
    )
    last_year_revenue = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name="Вычка LY"
    )
    current_year_revenue = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name="Вычка YTD"
    )
    tot_rating = models.CharField(max_length=50, verbose_name="Рейтинг за все время")
    lys_rating = models.CharField(max_length=50, verbose_name="Рейтинг за LY")
    cur_rating = models.CharField(max_length=50, verbose_name="Рейтинг по YTD")
    first_sale = models.DateField(verbose_name="Дата первой продажи")
    last_sale = models.DateField(verbose_name="Дата последней продажи")
    days_interval = models.IntegerField(verbose_name="Кол-во дней")
    sales_days = models.IntegerField(verbose_name="Кол-во дней с продажами")
    zeros_days = models.IntegerField(verbose_name="Кол-во дней без продаж")
    percent_zero = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name="Дней без продаж (%)"
    )
    tot_quant = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name="Кол-во продано всего (ед)"
    )
    mean_quant_zeros = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name="μ по дням (ед)"
    )
    monthly_sales_zero = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name="Ср кол-во за мес(ед)"
    )
    st_dev_with_zeros = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name="σ по дням (ед)"
    )
    cv_zeros = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name="cv по дням (ед)"
    )
    st_dev_quant = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name="x̄ по дням (ед)"
    )
    mean_quant = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name="s по дням (ед)"
    )
    cv = models.DecimalField(
        max_digits=12, decimal_places=2, verbose_name="cv` по дням (ед)"
    )
    demand_rank_zeros = models.CharField(
        max_length=50, verbose_name="Волотильность по cv"
    )
    demand_rank = models.CharField(max_length=50, verbose_name="Волотильность по cv`")

    class Meta:
        managed = False
        db_table = "mv_datamart_product"
        verbose_name = "Товар"
        verbose_name_plural = "Товары"

    def __str__(self):
        return f"{self.imt_name} ({self.nm_id})"


#    SELECT
#   t.created_date,
#   t.sale_date,
#   p.id  AS product_id,
#   bc.id AS barcode_id,
#   b.id  AS brand_id,
#   s.id  AS size_id,
#   c.id  AS country_id,
#   o.id  AS order_id,
#   w.id  AS warehouse_id,
#   case when t.transaction_type != 'Возврат' then t.amount else 0 end as amount_dt,
#   case when t.transaction_type = 'Возврат' then t.amount else 0 end as amount_cr,
#   case when t.transaction_type != 'Возврат' then t.payout_amount else 0 end as dt,
#   case when t.transaction_type = 'Возврат' then t.payout_amount else 0 end as cr,
#   t.transaction_type
# FROM public.fixed_bars AS t
# LEFT JOIN sales_product        AS p  ON p.wb_article = t.wb_article
# LEFT JOIN sales_brand          AS b  ON b.name       = t.brand
# LEFT JOIN sales_barcode        AS bc ON bc.barcode   = t.barcode
# LEFT JOIN sales_size           AS s  ON s.size       = t.size
# LEFT JOIN corporate_countries  AS c  ON t.country ~* c.regex_patterns
# LEFT JOIN sales_order          AS o  ON o.code       = t.order_id
# LEFT JOIN sales_warehouse      AS w  ON w.name       = t.warehouse;


# -- Даты (фильтр/сортировка)
# CREATE INDEX IF NOT EXISTS salesdata_created_date_idx
#   ON sales_salesdata (created_date);

# CREATE INDEX IF NOT EXISTS salesdata_sale_date_idx
#   ON sales_salesdata (sale_date);

# -- FK (частые фильтры/группировки)
# CREATE INDEX IF NOT EXISTS salesdata_product_id_idx
#   ON sales_salesdata (product_id);

# CREATE INDEX IF NOT EXISTS salesdata_barcode_id_idx
#   ON sales_salesdata (barcode_id);

# CREATE INDEX IF NOT EXISTS salesdata_brand_id_idx
#   ON sales_salesdata (brand_id);

# CREATE INDEX IF NOT EXISTS salesdata_size_id_idx
#   ON sales_salesdata (size_id);

# CREATE INDEX IF NOT EXISTS salesdata_country_id_idx
#   ON sales_salesdata (country_id);

# CREATE INDEX IF NOT EXISTS salesdata_order_id_idx
#   ON sales_salesdata (order_id);

# CREATE INDEX IF NOT EXISTS salesdata_warehouse_id_idx
#   ON sales_salesdata (warehouse_id);

# -- Композитные под отчёты "по периоду + измерение"
# CREATE INDEX IF NOT EXISTS salesdata_sale_date_product_idx
#   ON sales_salesdata (sale_date, product_id);

# CREATE INDEX IF NOT EXISTS salesdata_sale_date_brand_idx
#   ON sales_salesdata (sale_date, brand_id);

# CREATE INDEX IF NOT EXISTS salesdata_sale_date_warehouse_idx
#   ON sales_salesdata (sale_date, warehouse_id);

# -- Если часто фильтруешь по типу транзакции
# CREATE INDEX IF NOT EXISTS salesdata_transaction_type_idx
#   ON sales_salesdata (transaction_type);


class RetailSale(models.Model):
    """Розничные продажи и возвраты магазинов (выгрузка из 1С), построчно. Суммы — в валюте компании."""

    KIND_CHOICES = (("sale", "Продажа"), ("return", "Возврат"))

    owner = models.ForeignKey("corporate.Owners", on_delete=models.CASCADE, verbose_name="Компания")
    kind = models.CharField("Вид", max_length=10, choices=KIND_CHOICES, db_index=True)
    period = models.DateField("Месяц", db_index=True)
    doc_number = models.CharField("Документ", max_length=100)
    doc_date = models.DateTimeField("Дата", db_index=True)
    check_number = models.CharField("Чек продажи", max_length=100, blank=True, default="")
    check_date = models.DateTimeField("Дата чека продажи", null=True, blank=True)
    article_invoice = models.CharField("Артикул инвойс", max_length=100, blank=True, default="")
    article = models.CharField("Артикул", max_length=100, blank=True, default="", db_index=True)
    size = models.CharField("Размер", max_length=100, blank=True, default="")
    barcode = models.CharField("Штрихкод / код маркировки", max_length=255, blank=True, default="")
    name = models.CharField("Наименование", max_length=500, blank=True, default="")
    qty = models.DecimalField("Количество", max_digits=14, decimal_places=3, default=0)
    price = models.DecimalField("Цена", max_digits=16, decimal_places=2, default=0)
    amount = models.DecimalField("Сумма с НДС", max_digits=16, decimal_places=2, default=0)
    amount_novat = models.DecimalField("Сумма без НДС", max_digits=16, decimal_places=2, default=0)
    cost_unit = models.DecimalField("Себестоимость ед.", max_digits=16, decimal_places=2, default=0)
    cost_total = models.DecimalField("Себестоимость", max_digits=16, decimal_places=2, default=0)
    disc_manual_pct = models.DecimalField("Скидка ручная, %", max_digits=9, decimal_places=4, default=0)
    disc_manual_sum = models.DecimalField("Скидка ручная", max_digits=16, decimal_places=2, default=0)
    disc_auto_pct = models.DecimalField("Скидка авто, %", max_digits=9, decimal_places=4, default=0)
    disc_auto_sum = models.DecimalField("Скидка авто", max_digits=16, decimal_places=2, default=0)
    bonus_sum = models.DecimalField("Бонусы", max_digits=16, decimal_places=2, default=0)
    row_key = models.CharField("Ключ строки", max_length=40)
    source_file = models.CharField("Файл", max_length=255, blank=True, default="")
    source_sha1 = models.CharField("Отпечаток файла", max_length=40, blank=True, default="", db_index=True)

    class Meta:
        verbose_name = "Розничная продажа"
        verbose_name_plural = "Розничные продажи"
        constraints = [models.UniqueConstraint(fields=["owner", "row_key"], name="uniq_retailsale_owner_key")]
        indexes = [models.Index(fields=["owner", "period", "kind"], name="retailsale_owner_period_kind")]

    def __str__(self):
        return f"{self.get_kind_display()} {self.doc_number} от {self.doc_date:%d.%m.%Y}"


class RetailSaleName(models.Model):
    """Перевод наименований розничных товаров (армянский → русский) для дашборда и отчётов."""

    name = models.CharField("Наименование", max_length=500, unique=True)
    name_ru = models.CharField("По-русски", max_length=500, blank=True, default="")
    manual = models.BooleanField("Исправлено вручную", default=False,
                                 help_text="Автоперевод такую строку больше не трогает")
    updated_at = models.DateTimeField("Изменено", auto_now=True)

    class Meta:
        verbose_name = "Перевод наименования"
        verbose_name_plural = "Переводы наименований"
        ordering = ["name"]

    def __str__(self):
        return self.name_ru or self.name


# ── Армения, оперативные данные: витрины схемы am_dwh (заполняет команда am_dwh_sync) ──

class AmDwhSale(models.Model):
    """Строка чека или возврата с атрибутами товара и себестоимостью («Цена1» на дату чека, AMD)."""
    id = models.BigIntegerField(primary_key=True)
    kind = models.CharField(max_length=10)
    doc_number = models.CharField(max_length=50)
    line_no = models.IntegerField()
    ts = models.DateTimeField()
    d = models.DateField()
    store = models.CharField(max_length=200, null=True)
    article = models.CharField(max_length=100, null=True)
    size = models.CharField(max_length=100, null=True)
    name = models.CharField(max_length=500, null=True)
    brand = models.CharField(max_length=200, null=True)
    tg = models.CharField(max_length=200, null=True)
    tg_plus = models.CharField(max_length=200, null=True)
    division = models.CharField(max_length=200, null=True)
    gender = models.CharField(max_length=200, null=True)
    gender_plus = models.CharField(max_length=200, null=True)
    category = models.CharField(max_length=200, null=True)
    product_category = models.CharField(max_length=200, null=True)
    collection = models.CharField(max_length=200, null=True)
    country = models.CharField(max_length=200, null=True)
    color = models.CharField(max_length=200, null=True)
    qty = models.DecimalField(max_digits=15, decimal_places=3)
    price = models.DecimalField(max_digits=15, decimal_places=2, null=True)
    gross = models.DecimalField(max_digits=15, decimal_places=2, null=True)
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    disc_auto = models.DecimalField(max_digits=15, decimal_places=2)
    disc_manual = models.DecimalField(max_digits=15, decimal_places=2)
    bonus_spent = models.DecimalField(max_digits=15, decimal_places=2)
    cost = models.DecimalField(max_digits=15, decimal_places=2, null=True)
    cost_src = models.CharField(max_length=10, null=True)
    seller = models.CharField(max_length=200, null=True)
    customer_id = models.UUIDField(null=True)
    loyal = models.BooleanField()
    rate_rub = models.DecimalField(max_digits=12, decimal_places=6, null=True)

    class Meta:
        managed = False
        db_table = 'am_dwh"."mart_sales'
        verbose_name = "Армения: строка продаж (оперативно)"


class AmDwhStock(models.Model):
    """Текущий остаток по магазину, артикулу и размеру с продажами за 28 и 90 дней."""
    id = models.BigIntegerField(primary_key=True)
    store = models.CharField(max_length=200, null=True)
    store_type = models.CharField(max_length=20, null=True)
    article = models.CharField(max_length=100, null=True)
    size = models.CharField(max_length=100, null=True)
    name = models.CharField(max_length=500, null=True)
    brand = models.CharField(max_length=200, null=True)
    tg = models.CharField(max_length=200, null=True)
    tg_plus = models.CharField(max_length=200, null=True)
    division = models.CharField(max_length=200, null=True)
    gender = models.CharField(max_length=200, null=True)
    gender_plus = models.CharField(max_length=200, null=True)
    category = models.CharField(max_length=200, null=True)
    product_category = models.CharField(max_length=200, null=True)
    collection = models.CharField(max_length=200, null=True)
    country = models.CharField(max_length=200, null=True)
    color = models.CharField(max_length=200, null=True)
    on_hand = models.DecimalField(max_digits=15, decimal_places=3)
    reserved = models.DecimalField(max_digits=15, decimal_places=3)
    since = models.DateField(null=True)
    sold_28 = models.DecimalField(max_digits=15, decimal_places=3)
    sold_90 = models.DecimalField(max_digits=15, decimal_places=3)
    rev_90 = models.DecimalField(max_digits=15, decimal_places=2)
    last_sale = models.DateField(null=True)
    retail_price = models.DecimalField(max_digits=15, decimal_places=2, null=True)
    cost_unit = models.DecimalField(max_digits=15, decimal_places=2, null=True)
    rate_rub = models.DecimalField(max_digits=12, decimal_places=6, null=True)
    sales_to = models.DateField(null=True)

    class Meta:
        managed = False
        db_table = 'am_dwh"."mart_stock'
        verbose_name = "Армения: остаток (оперативно)"


class AmDwhStockDaily(models.Model):
    """Снимок остатков на конец дня по магазину и артикулу (пишет ночная загрузка am_dwh_sync --full)."""
    id = models.BigIntegerField(primary_key=True)
    d = models.DateField()
    store = models.CharField(max_length=200, null=True)
    article = models.CharField(max_length=100, null=True)
    name = models.CharField(max_length=500, null=True)
    brand = models.CharField(max_length=200, null=True)
    tg = models.CharField(max_length=200, null=True)
    collection = models.CharField(max_length=200, null=True)
    category = models.CharField(max_length=200, null=True)
    on_hand = models.DecimalField(max_digits=16, decimal_places=3, null=True)
    cost_unit = models.DecimalField(max_digits=16, decimal_places=2, null=True)
    retail_price = models.DecimalField(max_digits=16, decimal_places=2, null=True)
    rate_rub = models.DecimalField(max_digits=16, decimal_places=6, null=True)

    class Meta:
        managed = False
        db_table = 'am_dwh"."stock_daily'
        verbose_name = "Армения: остаток на конец дня"


class AmDwhPayment(models.Model):
    """Оплаты чеков по дням, магазинам и способам оплаты."""
    id = models.BigIntegerField(primary_key=True)
    d = models.DateField()
    store = models.CharField(max_length=200, null=True)
    method = models.CharField(max_length=30, null=True)
    method_name = models.CharField(max_length=200, null=True)
    amount = models.DecimalField(max_digits=15, decimal_places=2)
    checks = models.IntegerField()
    rate_rub = models.DecimalField(max_digits=12, decimal_places=6, null=True)

    class Meta:
        managed = False
        db_table = 'am_dwh"."mart_payments'
        verbose_name = "Армения: оплаты (оперативно)"


class AmDwhSync(models.Model):
    """Журнал загрузок из хранилища."""
    id = models.BigIntegerField(primary_key=True)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True)
    mode = models.CharField(max_length=20, null=True)
    ok = models.BooleanField(null=True)
    message = models.TextField(null=True)
    last_package = models.DateTimeField(null=True)
    data_to = models.DateTimeField(null=True)

    class Meta:
        managed = False
        db_table = 'am_dwh"."sync_log'
        verbose_name = "Армения: загрузка из хранилища"
