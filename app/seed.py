from __future__ import annotations

import json
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import RiskEntry, Study, StudyColumn, TeoEntry, Variant, utcnow


async def _seed_incose_vslam_study(session: AsyncSession) -> Study:
    t0 = utcnow() - timedelta(minutes=5)
    study = Study(
        title="Выбор VSLAM-модуля и бортового вычислителя для инспекционного БПЛА",
        goal=(
            "Подбор оптико-инерциального сенсора и вычислительного модуля для автономной навигации "
            "промышленного квадрокоптера внутри закрытых объектов без GPS (цеха, резервуары, тоннели). "
            "Жёсткие ограничения: масса модуля <= 250 г, энергопотребление <= 15 Вт, бюджет <= 1200 $ за комплект."
        ),
        author="Ведущий R&D-инженер (лаборатория БАС)",
        methodology="incose",
        currency="$",
        horizon_years=3,
        discount_rate_pct=12.0,
        finalist_ids_json="[]",
        created_at=t0,
        updated_at=t0,
    )
    session.add(study)
    await session.flush()

    columns_spec = [
        StudyColumn(
            study_id=study.id,
            order_index=0,
            key="weight",
            label="Масса комплекта",
            data_type="number",
            unit="г",
            limit_op="<=",
            limit_max=250.0,
            warn_margin_pct=10.0,
            is_scoring=True,
            score_direction="min",
            weight_pct=20.0,
        ),
        StudyColumn(
            study_id=study.id,
            order_index=1,
            key="power_w",
            label="Энергопотребление",
            data_type="number",
            unit="Вт",
            limit_op="<=",
            limit_max=15.0,
            warn_margin_pct=10.0,
            is_scoring=True,
            score_direction="min",
            weight_pct=15.0,
        ),
        StudyColumn(
            study_id=study.id,
            order_index=2,
            key="price",
            label="Цена комплекта",
            data_type="number",
            unit="$",
            limit_op="<=",
            limit_max=1200.0,
            warn_margin_pct=10.0,
            is_scoring=True,
            score_direction="min",
            weight_pct=20.0,
        ),
        StudyColumn(
            study_id=study.id,
            order_index=3,
            key="drift_pct",
            label="Дрейф VSLAM",
            data_type="number",
            unit="%",
            limit_op="<=",
            limit_max=1.5,
            warn_margin_pct=10.0,
            is_scoring=True,
            score_direction="min",
            weight_pct=25.0,
        ),
        StudyColumn(
            study_id=study.id,
            order_index=4,
            key="fps",
            label="Частота VIO",
            data_type="number",
            unit="Гц",
            limit_op=">=",
            limit_min=30.0,
            warn_margin_pct=10.0,
            is_scoring=True,
            score_direction="max",
            weight_pct=10.0,
        ),
        StudyColumn(
            study_id=study.id,
            order_index=5,
            key="temp_min",
            label="Мин. рабочая темп.",
            data_type="number",
            unit="°C",
            limit_op="<=",
            limit_max=-10.0,
            warn_margin_pct=15.0,
            is_scoring=False,
            score_direction="min",
            weight_pct=0.0,
        ),
        StudyColumn(
            study_id=study.id,
            order_index=6,
            key="eff_fps_w",
            label="Энергоэффективность VIO",
            data_type="formula",
            unit="Гц/Вт",
            formula_expr="=ROUND({fps}/{power_w}, 2)",
            limit_op="none",
            warn_margin_pct=10.0,
            is_scoring=True,
            score_direction="max",
            weight_pct=10.0,
        ),
        StudyColumn(
            study_id=study.id,
            order_index=7,
            key="cost_per_hz",
            label="Удельная цена за Гц",
            data_type="formula",
            unit="$/Гц",
            formula_expr="=ROUND({price}/{fps}, 2)",
            limit_op="none",
            warn_margin_pct=10.0,
            is_scoring=False,
            score_direction="min",
            weight_pct=0.0,
        ),
        StudyColumn(
            study_id=study.id,
            order_index=8,
            key="sdk_stack",
            label="Интерфейс и SDK",
            data_type="text",
            unit="—",
            limit_op="none",
            warn_margin_pct=0.0,
            is_scoring=False,
            score_direction="max",
            weight_pct=0.0,
        ),
    ]
    session.add_all(columns_spec)

    variants_data = [
        {
            "name": "OAK-D Pro W + Orin Nano 8GB Carrier",
            "vendor": "Luxonis / Seeed Studio",
            "trl": 8,
            "source_url": "https://docs.luxonis.com/hardware/products/OAK-D%20Pro%20W",
            "notes": "Активная ИК-подсветка + широкий угол 150°, аппаратный стерео-матчинг.",
            "values": {
                "weight": 198.0,
                "power_w": 11.5,
                "price": 840.0,
                "drift_pct": 0.65,
                "fps": 60.0,
                "temp_min": -20.0,
                "sdk_stack": "USB 3.2 / DepthAI + Isaac ROS VSLAM",
            },
        },
        {
            "name": "RealSense D455f + Orin NX 16GB Lite",
            "vendor": "Intel / ConnectTech",
            "trl": 9,
            "source_url": "https://www.intelrealsense.com/depth-camera-d455/",
            "notes": "ИК-фильтр от бликов, зрелый стек cuVSLAM, масса в жёлтой зоне приближения.",
            "values": {
                "weight": 238.0,
                "power_w": 13.8,
                "price": 1120.0,
                "drift_pct": 0.52,
                "fps": 90.0,
                "temp_min": -15.0,
                "sdk_stack": "USB 3.2 / ROS2 Humble + cuVSLAM",
            },
        },
        {
            "name": "ModalAI VOXL 2 (QRB5165 + Dual Tracking)",
            "vendor": "ModalAI",
            "trl": 9,
            "source_url": "https://www.modalai.com/pages/voxl-2",
            "notes": "Сверхлёгкий полётный + VSLAM-вычислитель на Snapdragon QRB5165.",
            "values": {
                "weight": 82.0,
                "power_w": 7.5,
                "price": 1095.0,
                "drift_pct": 0.85,
                "fps": 50.0,
                "temp_min": -20.0,
                "sdk_stack": "MIPI CSI-2 / PX4 + OpenVINS SDK",
            },
        },
        {
            "name": "e-con TaraXL + RK3588 NPU Module",
            "vendor": "e-con Systems / Radxa",
            "trl": 7,
            "source_url": "https://www.e-consystems.com/3d-usb-stereo-camera.asp",
            "notes": "Бюджетная альтернатива, требует портирования стерео-одометрии под RK3588.",
            "values": {
                "weight": 175.0,
                "power_w": 9.2,
                "price": 560.0,
                "drift_pct": 1.25,
                "fps": 32.0,
                "temp_min": -15.0,
                "sdk_stack": "USB 3.0 / ROS2 + ORB-SLAM3",
            },
        },
        {
            "name": "Basler Dart Dual + Raspberry Pi CM5",
            "vendor": "Basler / Raspberry Pi",
            "trl": 6,
            "source_url": "https://www.baslerweb.com/en/cameras/dart/",
            "notes": "Низкая цена, но дрейф и частота на границе допустимого буфера.",
            "values": {
                "weight": 145.0,
                "power_w": 8.0,
                "price": 490.0,
                "drift_pct": 1.42,
                "fps": 30.0,
                "temp_min": -10.0,
                "sdk_stack": "MIPI / VINS-Fusion CPU",
            },
        },
        {
            "name": "Stereolabs ZED X + Jetson AGX Orin 32GB",
            "vendor": "Stereolabs / NVIDIA",
            "trl": 9,
            "source_url": "https://www.stereolabs.com/products/zed-x",
            "notes": "Высочайшая точность GMSL2, но превышены лимиты массы, мощности и бюджета.",
            "values": {
                "weight": 465.0,
                "power_w": 28.0,
                "price": 1950.0,
                "drift_pct": 0.35,
                "fps": 120.0,
                "temp_min": -20.0,
                "sdk_stack": "GMSL2 / ZED SDK 4 + ROS2",
            },
        },
        {
            "name": "Livox Mid-360 Hybrid LiDAR-IMU + NUC",
            "vendor": "Livox / ASUS",
            "trl": 8,
            "source_url": "https://www.livoxtech.com/mid-360",
            "notes": "Отличный SLAM в темноте, но один только сенсор весит 265 г (с вычислителем 490 г).",
            "values": {
                "weight": 490.0,
                "power_w": 19.5,
                "price": 1350.0,
                "drift_pct": 0.30,
                "fps": 40.0,
                "temp_min": -20.0,
                "sdk_stack": "Ethernet / FAST-LIO2",
            },
        },
        {
            "name": "Orbbec Astra+ Commercial ToF Kit",
            "vendor": "Orbbec",
            "trl": 7,
            "source_url": "https://www.orbbec.com/products/structured-light-camera/",
            "notes": "Коммерческий температурный диапазон от 0 °C и высокий дрейф на больших дистанциях.",
            "values": {
                "weight": 210.0,
                "power_w": 10.0,
                "price": 430.0,
                "drift_pct": 2.15,
                "fps": 30.0,
                "temp_min": 0.0,
                "sdk_stack": "USB 3.0 / OpenNI2 + RTAB-Map",
            },
        },
    ]

    variant_objs: list[Variant] = []
    for vd in variants_data:
        v_obj = Variant(
            study_id=study.id,
            name=vd["name"].strip(),
            vendor=vd["vendor"],
            trl=vd["trl"],
            source_url=vd["source_url"],
            notes=vd["notes"],
            values_json=json.dumps(vd["values"], ensure_ascii=False),
        )
        variant_objs.append(v_obj)
    session.add_all(variant_objs)
    await session.flush()

    teo_specs = [
        TeoEntry(
            study_id=study.id,
            variant_id=variant_objs[0].id,
            capex_purchase=8400.0,
            capex_delivery=650.0,
            capex_nre=1850.0,
            capex_integration=2200.0,
            capex_training=900.0,
            opex_maintenance=850.0,
            opex_consumables=400.0,
            opex_licenses=0.0,
            opex_energy=180.0,
            annual_benefit=11500.0,
            salvage_value=1100.0,
            pos_pct=90.0,
        ),
        TeoEntry(
            study_id=study.id,
            variant_id=variant_objs[1].id,
            capex_purchase=11200.0,
            capex_delivery=800.0,
            capex_nre=950.0,
            capex_integration=1900.0,
            capex_training=700.0,
            opex_maintenance=950.0,
            opex_consumables=500.0,
            opex_licenses=0.0,
            opex_energy=220.0,
            annual_benefit=12200.0,
            salvage_value=1400.0,
            pos_pct=95.0,
        ),
        TeoEntry(
            study_id=study.id,
            variant_id=variant_objs[2].id,
            capex_purchase=10950.0,
            capex_delivery=1150.0,
            capex_nre=1200.0,
            capex_integration=1800.0,
            capex_training=1200.0,
            opex_maintenance=700.0,
            opex_consumables=350.0,
            opex_licenses=300.0,
            opex_energy=120.0,
            annual_benefit=13400.0,
            salvage_value=1650.0,
            pos_pct=95.0,
        ),
        TeoEntry(
            study_id=study.id,
            variant_id=variant_objs[3].id,
            capex_purchase=5600.0,
            capex_delivery=500.0,
            capex_nre=4800.0,
            capex_integration=2900.0,
            capex_training=1100.0,
            opex_maintenance=1100.0,
            opex_consumables=450.0,
            opex_licenses=0.0,
            opex_energy=160.0,
            annual_benefit=10800.0,
            salvage_value=600.0,
            pos_pct=78.0,
        ),
    ]
    session.add_all(teo_specs)

    risk_specs = [
        RiskEntry(
            study_id=study.id,
            variant_id=variant_objs[2].id,
            description="Экспортные ограничения и сроки поставки плат ModalAI из США (до 8–10 недель)",
            probability=4,
            impact=4,
            mitigation="Формирование страхового складского резерва (ЗИП 30%) и параллельная квалификация OAK-D Pro W",
        ),
        RiskEntry(
            study_id=study.id,
            variant_id=variant_objs[0].id,
            description="Деградация стерео-глубины на однотонных металлических стенках резервуаров",
            probability=3,
            impact=3,
            mitigation="Включение лазерного проектора текстуры (IR Dot Projector) и комплексирование с IMU 200 Гц",
        ),
        RiskEntry(
            study_id=study.id,
            variant_id=variant_objs[1].id,
            description="Минимальный запас по массе полезной нагрузки (238 г из 250 г) снижает время полёта на ~2 мин",
            probability=3,
            impact=2,
            mitigation="Демонтаж штатного алюминиевого корпуса D455f и переход на бескорпусную OEM-версию D455e (-35 г)",
        ),
    ]
    session.add_all(risk_specs)
    return study


async def _seed_gost_kz_niokr_study(session: AsyncSession) -> Study:
    """Seeds default GOST / Republic of Kazakhstan НИОКР demo case (USD $ default + KZT ₸ dual calculation)."""
    now = utcnow()
    study = Study(
        title="НИОКР: Взрывозащищённый комплекс радарно-оптической навигации шахтной ПДМ (ГОСТ / РК)",
        goal=(
            "Разработка и технико-экономическое обоснование выбора аппаратно-программного комплекса "
            "предотвращения столкновений и автономной навигации подземных погрузочно-доставочных машин (ПДМ) "
            "для запылённых горных выработок рудников РК. Требования ТЗ по ГОСТ 15.101 и ТР ТС 012/2011: "
            "дальность в пыли >= 25 м, погрешность <= 8 см, энергопотребление искробезопасной цепи <= 18 Вт, "
            "стоимость серийного комплекта <= 4 800 $ (2 400 тыс. ₸ при курсе 500 ₸/$)."
        ),
        author="Отдел НИОКР и автоматизации ГМК (г. Караганда / г. Алматы)",
        methodology="gost_kz",
        topic_code="НИОКР-ГМК-2026/01-ОКР",
        udk_code="УДК 622.272:681.518 / МРНТИ 52.13.25",
        org_name="ТОО «КазГеоАвтоматика»",
        approver_info="Главный инженер — тех. директор _______________ А.К. Сериков",
        funding_source="sgd_1pct",
        currency="$",
        exchange_rate_kzt=500.0,
        horizon_years=5,
        discount_rate_pct=14.0,
        cit_rate_pct=20.0,
        vat_rate_pct=16.0,
        vat_recoverable=True,
        niokr_tax_incentive=True,
        finalist_ids_json="[]",
        created_at=now,
        updated_at=now,
    )
    session.add(study)
    await session.flush()

    cols = [
        StudyColumn(
            study_id=study.id,
            order_index=0,
            key="range_dust_m",
            label="Дальность обнаружения в пыли",
            data_type="number",
            unit="м",
            limit_op=">=",
            limit_min=25.0,
            warn_margin_pct=10.0,
            is_scoring=True,
            score_direction="max",
            weight_pct=25.0,
        ),
        StudyColumn(
            study_id=study.id,
            order_index=1,
            key="err_cm",
            label="Погрешность позиционирования",
            data_type="number",
            unit="см",
            limit_op="<=",
            limit_max=8.0,
            warn_margin_pct=10.0,
            is_scoring=True,
            score_direction="min",
            weight_pct=20.0,
        ),
        StudyColumn(
            study_id=study.id,
            order_index=2,
            key="power_ex_w",
            label="Мощность цепи Ex ib",
            data_type="number",
            unit="Вт",
            limit_op="<=",
            limit_max=18.0,
            warn_margin_pct=10.0,
            is_scoring=True,
            score_direction="min",
            weight_pct=15.0,
        ),
        StudyColumn(
            study_id=study.id,
            order_index=3,
            key="unit_cost_usd",
            label="Себестоимость комплекта",
            data_type="number",
            unit="$",
            limit_op="<=",
            limit_max=4800.0,
            warn_margin_pct=10.0,
            is_scoring=True,
            score_direction="min",
            weight_pct=20.0,
        ),
        StudyColumn(
            study_id=study.id,
            order_index=4,
            key="mtbf_kh",
            label="Наработка на отказ (MTBF)",
            data_type="number",
            unit="тыс. ч",
            limit_op=">=",
            limit_min=15.0,
            warn_margin_pct=10.0,
            is_scoring=True,
            score_direction="max",
            weight_pct=10.0,
        ),
        StudyColumn(
            study_id=study.id,
            order_index=5,
            key="spec_range_cost",
            label="Дальность на 1 тыс. $",
            data_type="formula",
            unit="м/тыс. $",
            formula_expr="=ROUND(({range_dust_m}*1000)/{unit_cost_usd}, 2)",
            limit_op="none",
            warn_margin_pct=10.0,
            is_scoring=True,
            score_direction="max",
            weight_pct=10.0,
        ),
        StudyColumn(
            study_id=study.id,
            order_index=6,
            key="ex_cert",
            label="Исполнение ТР ТС 012 / ГОСТ",
            data_type="text",
            unit="—",
            limit_op="none",
            warn_margin_pct=0.0,
            is_scoring=False,
            score_direction="max",
            weight_pct=0.0,
        ),
    ]
    session.add_all(cols)

    kz_variants = [
        {
            "name": "ОКР «Тулпар-Радар 77Ex» (MIMO 77 ГГц + тепловизор СТ-KZ)",
            "vendor": "ТОО «КазГеоАвтоматика» (РК, г. Караганда)",
            "trl": 8,
            "source_url": "https://qazindustry.gov.kz/",
            "notes": "Отечественная ОКР: локализация корпуса Ex d/ib IP68 и ПО комплексирования в РК (ВЦ 68%).",
            "values": {
                "range_dust_m": 45.0,
                "err_cm": 4.2,
                "power_ex_w": 12.5,
                "unit_cost_usd": 3300.0,
                "mtbf_kh": 28.0,
                "ex_cert": "РВ Ex ib d I Mb X / IP68 (ГОСТ 31610.11)",
            },
        },
        {
            "name": "ОКР «Кенши-Стерео ИК + Радар 60 ГГц» (сборка СЭЗ ПИТ)",
            "vendor": "Консорциум СЭЗ «ПИТ Алатау» / Назарбаев Университет",
            "trl": 7,
            "source_url": "https://science-fund.kz/",
            "notes": "Высокая точность контура выработки, требует приёмочных шахтных испытаний по ПМИ (УГТ 7).",
            "values": {
                "range_dust_m": 38.0,
                "err_cm": 3.5,
                "power_ex_w": 14.8,
                "unit_cost_usd": 2960.0,
                "mtbf_kh": 22.0,
                "ex_cert": "РВ Ex ib I Mb / IP67 (проект ТУ РК)",
            },
        },
        {
            "name": "Базовый образец: SICK LMS511 HeavyDuty в Ex-оболочке",
            "vendor": "SICK AG (импортный аналог рудника)",
            "trl": 9,
            "source_url": "https://www.sick.com/",
            "notes": "Эксплуатируемый на руднике базовый эталон сравнения по ГОСТ 2.116; деградирует в густой пыли.",
            "values": {
                "range_dust_m": 28.0,
                "err_cm": 6.5,
                "power_ex_w": 16.8,
                "unit_cost_usd": 4560.0,
                "mtbf_kh": 24.0,
                "ex_cert": "Ex d I Mb / IP67 (импорт, низкая ВЦ)",
            },
        },
        {
            "name": "Модуль «Сарыарка-УЗ/Радар Лайт» (бюджетная модернизация)",
            "vendor": "ТОО «ПромПрибор-ВКО» (г. Усть-Каменогорск)",
            "trl": 8,
            "source_url": "https://gov.kz/",
            "notes": "Минимальная цена и высокая локализация, но дальность и погрешность близки к пределу ТЗ.",
            "values": {
                "range_dust_m": 26.5,
                "err_cm": 7.6,
                "power_ex_w": 10.5,
                "unit_cost_usd": 2500.0,
                "mtbf_kh": 19.0,
                "ex_cert": "РВ Ex ib I Mb / IP67 (СТ-KZ)",
            },
        },
        {
            "name": "Ouster OS1-64 Industrial LiDAR (без радарного канала)",
            "vendor": "Ouster Inc. (США)",
            "trl": 9,
            "source_url": "https://ouster.com/",
            "notes": "Отсеян по ТЗ: в густой рудничной пыли оптический луч гаснет на 14 м (< 25 м), превышен бюджет.",
            "values": {
                "range_dust_m": 14.0,
                "err_cm": 3.0,
                "power_ex_w": 21.0,
                "unit_cost_usd": 5900.0,
                "mtbf_kh": 20.0,
                "ex_cert": "Нет рудничного сертификата РВ Ex (ТР ТС 012)",
            },
        },
        {
            "name": "Прототип ToF-камеры «Шахтёр-Вижн М1» (лабораторный макет)",
            "vendor": "КБ Автоматики",
            "trl": 5,
            "source_url": "",
            "notes": "Отсеян по ТЗ: дальность 18 м (< 25 м), наработка на отказ 11 тыс. ч (< 15 тыс. ч).",
            "values": {
                "range_dust_m": 18.0,
                "err_cm": 9.4,
                "power_ex_w": 13.0,
                "unit_cost_usd": 2200.0,
                "mtbf_kh": 11.0,
                "ex_cert": "Макет без взрывозащиты",
            },
        },
    ]

    v_objs: list[Variant] = []
    for vd in kz_variants:
        vo = Variant(
            study_id=study.id,
            name=vd["name"],
            vendor=vd["vendor"],
            trl=vd["trl"],
            source_url=vd["source_url"],
            notes=vd["notes"],
            values_json=json.dumps(vd["values"], ensure_ascii=False),
        )
        v_objs.append(vo)
    session.add_all(v_objs)
    await session.flush()

    study.baseline_variant_id = v_objs[2].id
    study.finalist_ids = [v_objs[0].id, v_objs[1].id, v_objs[2].id]

    # Financial figures in USD ($) by default (with parallel automatic KZT ₸ calculation at 500 ₸/$)
    session.add_all(
        [
            TeoEntry(
                study_id=study.id,
                variant_id=v_objs[0].id,  # ОКР Тулпар-Радар 77Ex (УГТ 8, ВЦ 68%)
                capex_purchase=49_500.0,
                capex_delivery=1_900.0,
                capex_nre=29_000.0,
                capex_integration=8_400.0,
                capex_training=2_800.0,
                opex_maintenance=5_200.0,
                opex_consumables=2_400.0,
                opex_licenses=0.0,
                opex_energy=700.0,
                annual_benefit=59_000.0,
                salvage_value=7_000.0,
                pos_pct=90.0,
                local_content_pct=68.0,
            ),
            TeoEntry(
                study_id=study.id,
                variant_id=v_objs[1].id,  # ОКР Кенши-Стерео (УГТ 7, ВЦ 54%)
                capex_purchase=44_400.0,
                capex_delivery=1_700.0,
                capex_nre=39_600.0,
                capex_integration=9_600.0,
                capex_training=3_200.0,
                opex_maintenance=6_200.0,
                opex_consumables=3_000.0,
                opex_licenses=800.0,
                opex_energy=840.0,
                annual_benefit=56_000.0,
                salvage_value=5_600.0,
                pos_pct=80.0,
                local_content_pct=54.0,
            ),
            TeoEntry(
                study_id=study.id,
                variant_id=v_objs[2].id,  # Базовый образец SICK LMS511 (импорт, УГТ 9, ВЦ 8%)
                capex_purchase=68_400.0,
                capex_delivery=9_200.0,
                capex_nre=3_600.0,
                capex_integration=7_800.0,
                capex_training=2_200.0,
                opex_maintenance=9_800.0,
                opex_consumables=6_800.0,
                opex_licenses=2_400.0,
                opex_energy=960.0,
                annual_benefit=48_000.0,
                salvage_value=5_000.0,
                pos_pct=95.0,
                local_content_pct=8.0,
            ),
            TeoEntry(
                study_id=study.id,
                variant_id=v_objs[3].id,  # Сарыарка-УЗ/Радар Лайт (УГТ 8, ВЦ 75%)
                capex_purchase=37_500.0,
                capex_delivery=1_200.0,
                capex_nre=13_000.0,
                capex_integration=6_400.0,
                capex_training=1_800.0,
                opex_maintenance=4_800.0,
                opex_consumables=2_200.0,
                opex_licenses=0.0,
                opex_energy=580.0,
                annual_benefit=43_000.0,
                salvage_value=4_000.0,
                pos_pct=88.0,
                local_content_pct=75.0,
            ),
        ]
    )

    session.add_all(
        [
            RiskEntry(
                study_id=study.id,
                variant_id=v_objs[0].id,
                description="Задержка сертификационных испытаний взрывозащиты РВ Ex по ТР ТС 012/2011 в органе ЕАЭС",
                probability=3,
                impact=4,
                mitigation="Предварительная экспертиза РКД литеры «О» в аккредитованной лаборатории РК на этапе техпроекта",
            ),
            RiskEntry(
                study_id=study.id,
                variant_id=v_objs[1].id,
                description="Ложные срабатывания стереокамеры при обводнении и забрызгивании грязью в выработке",
                probability=4,
                impact=4,
                mitigation="Перенос приоритета торможения ПДМ на миллиметровый радарный канал + пневмоочистка оптики",
            ),
            RiskEntry(
                study_id=study.id,
                variant_id=v_objs[2].id,
                description="Валютный риск (курс EUR/KZT) и сроки поставки импортного ЗИП SICK свыше 14 недель",
                probability=4,
                impact=5,
                mitigation="Переход на отечественный комплекс «Тулпар-Радар 77Ex» с локализацией ЗИП в Караганде (ВЦ 68%)",
            ),
        ]
    )
    return study


async def ensure_demo_seed(session: AsyncSession) -> None:
    """
    Seeds the database with both the default Kazakhstan GOST НИОКР study (₸)
    and the International INCOSE VSLAM study ($) when initializing.
    Also upgrades an existing pre-GOST demo database by adding the KZ GOST study.
    """
    res = await session.execute(select(Study))
    existing_studies = list(res.scalars().all())

    if not existing_studies:
        await _seed_incose_vslam_study(session)
        await _seed_gost_kz_niokr_study(session)
        await session.commit()
        return

    # If upgrading an existing DB that only had the VSLAM study before GOST/KZ was introduced:
    has_gost = any(s.methodology == "gost_kz" for s in existing_studies)
    if not has_gost and len(existing_studies) == 1 and "VSLAM" in existing_studies[0].title:
        existing_studies[0].methodology = "incose"
        await _seed_gost_kz_niokr_study(session)
        await session.commit()
