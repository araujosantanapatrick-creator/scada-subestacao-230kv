# -*- coding: utf-8 -*-
"""Exporta o modelo efetivo do SCADA 230 kV em SCL/ICD (IEC 61850)."""

from xml.etree import ElementTree as ET
from pathlib import Path

NS = "http://www.iec.ch/61850/2003/SCL"
ET.register_namespace("", NS)


def _tag(name):
    return f"{{{NS}}}{name}"


def _sub(parent, tag_name, **attrs):
    return ET.SubElement(
        parent,
        _tag(tag_name),
        {k: str(v) for k, v in attrs.items() if v is not None}
    )


def _fcda(ds, ln_class, ln_inst, do_name, da_name, fc):
    _sub(
        ds, "FCDA",
        ldInst="Bay_L1_TR1",
        prefix="",
        lnClass=ln_class,
        lnInst=ln_inst,
        doName=do_name,
        daName=da_name,
        fc=fc
    )


def _make_dataset(ln0, name, members):
    ds = _sub(ln0, "DataSet", name=name, desc=f"Dataset {name}")
    for member in members:
        _fcda(ds, *member)
    return ds


def _make_report(ln0, name, dataset, buffered):
    rc = _sub(
        ln0, "ReportControl",
        name=name,
        rptID=name,
        datSet=dataset,
        confRev="1",
        buffered=str(buffered).lower(),
        bufTime="50" if buffered else None,
        intgPd="60000"
    )

    _sub(
        rc, "TrgOps",
        dchg="true",
        qchg="false",
        dupd="false",
        period="true",
        gi="true"
    )

    _sub(
        rc, "OptFields",
        seqNum="true",
        timeStamp="true",
        reasonCode="true",
        dataSet="true",
        dataRef="true",
        entryID="true" if buffered else "false",
        configRef="true",
        bufOvfl="true" if buffered else "false"
    )

    _sub(rc, "RptEnabled", max="1")
    return rc


def _add_dotype(parent, ident, cdc, children):
    do = _sub(parent, "DOType", id=ident, cdc=cdc)
    for kind, attrs in children:
        _sub(do, kind, **attrs)
    return do


def _validate_references(root):
    ids = {
        element.get("id")
        for element in root.iter()
        if element.get("id")
    }

    for element in root.iter():
        for attribute in ("lnType",):
            reference = element.get(attribute)
            if reference and reference not in ids:
                raise ValueError(
                    f"Referência SCL inexistente: "
                    f"{element.tag.split('}')[-1]} "
                    f"{attribute}={reference}"
                )

    ln0 = root.find(f".//{_tag('LDevice')}/{_tag('LN0')}")
    if ln0 is None:
        raise ValueError("LN0 não encontrado no modelo SCL.")

    datasets = {
        element.get("name")
        for element in ln0.findall(_tag("DataSet"))
    }

    for control in ln0.findall(_tag("GSEControl")):
        dataset = control.get("datSet")
        if dataset not in datasets:
            raise ValueError(
                f"GOOSE {control.get('name')} referencia "
                f"DataSet inexistente: {dataset}"
            )

    for control in ln0.findall(_tag("ReportControl")):
        dataset = control.get("datSet")
        if dataset not in datasets:
            raise ValueError(
                f"Report {control.get('name')} referencia "
                f"DataSet inexistente: {dataset}"
            )


def export_scl_icd(path, mms_ip="192.168.199.10", mms_port=102):
    """Gera o ICD do SCADA 230 kV."""

    root = ET.Element(
        _tag("SCL"),
        {
            "version": "2007",
            "revision": "B",
            "release": "4"
        }
    )

    _sub(
        root, "Header",
        id="SCADA_230kV_ICD",
        version="1",
        revision="1",
        toolID="SCADA_230kV"
    )

    # Comunicação
    comm = _sub(root, "Communication")
    subnet = _sub(comm, "SubNetwork", name="StationLAN", type="8-MMS")

    cap = _sub(
        subnet, "ConnectedAP",
        iedName="E230kV_Substation",
        apName="AP1"
    )

    addr = _sub(cap, "Address")
    _sub(addr, "P", type="IP").text = str(mms_ip)
    _sub(addr, "P", type="IP-SUBNET").text = "255.255.255.0"
    _sub(addr, "P", type="MMS-Port").text = str(int(mms_port))

    # Endereçamento GOOSE — APPIDs e MACs batendo com o que o IEDScout publica
    gse_cfg = [
        ("gcb01", "0001", "01-0C-CD-01-00-00"),
        ("gcb89BP", "0002", "01-0C-CD-01-00-02"),
        ("gcb89T1", "0003", "01-0C-CD-01-00-03"),
    ]

    for cb_name, appid, mac in gse_cfg:
        gse = _sub(cap, "GSE", ldInst="Bay_L1_TR1", cbName=cb_name)
        gaddr = _sub(gse, "Address")
        _sub(gaddr, "P", type="MAC-Address").text = mac
        _sub(gaddr, "P", type="APPID").text = appid
        _sub(gaddr, "P", type="VLAN-ID").text = "000"
        _sub(gaddr, "P", type="VLAN-PRIORITY").text = "4"

    # IED
    ied = _sub(
        root, "IED",
        name="E230kV_Substation",
        type="SCADA",
        manufacturer="Projeto SCADA 230kV",
        configVersion="1"
    )

    services = _sub(ied, "Services")
    _sub(services, "GetDirectory", max="1")
    _sub(services, "GetDataObjectDefinition", max="1")
    _sub(services, "GetDataSetValue", max="1")
    _sub(services, "SetDataSetValue", max="0")
    _sub(services, "DataSetDirectory", max="1", maxAttributes="20")
    _sub(services, "ReadWrite", max="1")
    _sub(services, "ConfReportControl", max="0")
    _sub(services, "GOOSE", max="3")
    _sub(services, "GSSE", max="0")
    _sub(services, "FileHandling", max="0")
    _sub(
        services, "ReportSettings",
        cbName="Fix", datSet="Fix", optFields="Fix",
        bufTime="Fix", trgOps="Fix", intgPd="Fix"
    )

    ap = _sub(ied, "AccessPoint", name="AP1")
    server = _sub(ap, "Server")
    ld = _sub(server, "LDevice", inst="Bay_L1_TR1")

    ln0 = _sub(ld, "LN0", lnClass="LLN0", inst="", lnType="LT_LLN0")

    # DataSet dsBay: 9 membros na ordem que o SCADA/IEDScout espera
    ds_bay = [
        ("XCBR", "1", "Pos", "stVal", "ST"),        # 52L1
        ("XCBR", "2", "Pos", "stVal", "ST"),        # 52L2
        ("XSWI", "1_BP", "Pos", "stVal", "ST"),     # 89BP
        ("XSWI", "2_T1", "Pos", "stVal", "ST"),     # 89T1
        ("MMXU", "1", "Hz", "mag.f", "MX"),         # Frequência
        ("MMXU", "1", "V", "mag.f", "MX"),          # Tensão
        ("MMXU", "1", "A", "mag.f", "MX"),          # Corrente
        ("PTUF", "1", "Op", "general", "ST"),       # 81U
        ("PTOF", "1", "Op", "general", "ST"),       # 81O
    ]

    # Datasets dos seccionadores: 1 membro (Pos.stVal) — igual ao que o IEDScout publica
    ds_89bp = [
        ("XSWI", "1_BP", "Pos", "stVal", "ST"),
    ]

    ds_89t1 = [
        ("XSWI", "2_T1", "Pos", "stVal", "ST"),
    ]

    _make_dataset(ln0, "dsBay", ds_bay)
    _make_dataset(ln0, "ds52L2", ds_bay)
    _make_dataset(ln0, "ds89BP", ds_89bp)
    _make_dataset(ln0, "ds89T1", ds_89t1)
    _make_dataset(ln0, "dsGse89BP", ds_89bp)
    _make_dataset(ln0, "dsGse89T1", ds_89t1)

    # DataSet de proteções (todos os disparos)
    ds_prot = [
        ("PTUF", "1", "Op", "general", "ST"),   # 81U
        ("PTOF", "1", "Op", "general", "ST"),   # 81O
        ("PTOC", "1", "Op", "general", "ST"),   # 50/51
        ("PDIS", "1", "Op", "general", "ST"),   # 21
        ("PDIF", "1", "Op", "general", "ST"),   # 87T
        ("PIOC", "1", "Op", "general", "ST"),   # 67
        ("PTOV", "1", "Op", "general", "ST"),   # 59
        ("RSYN", "1", "Op", "general", "ST"),   # 25
    ]
    _make_dataset(ln0, "dsProt", ds_prot)

    # Reports MMS
    for idx, dataset in (
        ("01", "dsBay"),
        ("02", "ds52L2"),
        ("03", "ds89BP"),
        ("04", "ds89T1"),
        ("05", "dsProt"),
    ):
        _make_report(ln0, f"urcb{idx}", dataset, False)
        _make_report(ln0, f"brcb{idx}", dataset, True)

    # GOOSE Control Blocks — GoID 0001/0002/0003 (igual ao IEDScout)
    for cb_name, dataset, appid in (
        ("gcb01", "dsBay", "0001"),
        ("gcb89BP", "dsGse89BP", "0002"),
        ("gcb89T1", "dsGse89T1", "0003")
    ):
        _sub(
            ln0, "GSEControl",
            name=cb_name,
            datSet=dataset,
            appID=appid,
            confRev="1",
            type="GOOSE"
        )

    # Nós lógicos
    for ln_class, inst, ln_type in (
        ("XCBR", "1", "LT_XCBR"),
        ("XCBR", "2", "LT_XCBR"),
        ("XSWI", "1_BP", "LT_XSWI"),
        ("XSWI", "2_T1", "LT_XSWI"),
        ("MMXU", "1", "LT_MMXU"),
        ("PTUF", "1", "LT_PTUF"),
        ("PTOF", "1", "LT_PTOF"),
        ("PTOC", "1", "LT_PTOC"),
        ("PDIS", "1", "LT_PDIS"),
        ("PDIF", "1", "LT_PDIF"),
        ("PIOC", "1", "LT_PIOC"),
        ("PTOV", "1", "LT_PTOV"),
        ("RSYN", "1", "LT_RSYN"),
    ):
        _sub(
            ld, "LN",
            prefix="",
            lnClass=ln_class,
            inst=inst,
            lnType=ln_type
        )

    # DataTypeTemplates
    dtt = _sub(root, "DataTypeTemplates")

    _sub(dtt, "LNodeType", id="LT_LLN0", lnClass="LLN0")

    # XCBR
    lnt = _sub(dtt, "LNodeType", id="LT_XCBR", lnClass="XCBR")
    _sub(lnt, "DO", name="Pos", type="DOT_DPC")

    # XSWI
    lnt = _sub(dtt, "LNodeType", id="LT_XSWI", lnClass="XSWI")
    _sub(lnt, "DO", name="Pos", type="DOT_DPC")

    # MMXU: Hz, V e A
    lnt = _sub(dtt, "LNodeType", id="LT_MMXU", lnClass="MMXU")
    _sub(lnt, "DO", name="Hz", type="DOT_MV")
    _sub(lnt, "DO", name="V", type="DOT_MV")
    _sub(lnt, "DO", name="A", type="DOT_MV")

    # Proteções — todas com Op.general
    for ident, ln_class in (
        ("LT_PTUF", "PTUF"),
        ("LT_PTOF", "PTOF"),
        ("LT_PTOC", "PTOC"),
        ("LT_PDIS", "PDIS"),
        ("LT_PDIF", "PDIF"),
        ("LT_PIOC", "PIOC"),
        ("LT_PTOV", "PTOV"),
        ("LT_RSYN", "RSYN"),
    ):
        lnt = _sub(dtt, "LNodeType", id=ident, lnClass=ln_class)
        _sub(lnt, "DO", name="Op", type="DOT_SPS")

    # Tipos de dados
    _add_dotype(
        dtt, "DOT_DPC", "DPC",
        [
            ("DA", {"name": "stVal", "bType": "Dbpos", "fc": "ST", "dchg": "true"}),
            ("DA", {"name": "q", "bType": "Quality", "fc": "ST"}),
            ("DA", {"name": "t", "bType": "Timestamp", "fc": "ST"}),
            ("DA", {"name": "ctlModel", "bType": "Enum", "type": "ET_CtlModel", "fc": "CF"}),
            ("SDO", {"name": "Oper", "type": "DOT_Oper"})
        ]
    )

    _add_dotype(
        dtt, "DOT_Oper", "SPC",
        [
            ("DA", {"name": "ctlVal", "bType": "Dbpos", "fc": "CO"}),
            ("SDO", {"name": "origin", "type": "DOT_Origin"}),
            ("DA", {"name": "ctlNum", "bType": "INT8U", "fc": "CO"}),
            ("DA", {"name": "T", "bType": "Timestamp", "fc": "CO"}),
            ("DA", {"name": "Test", "bType": "BOOLEAN", "fc": "CO"}),
            ("DA", {"name": "Check", "bType": "Check", "fc": "CO"})
        ]
    )

    _add_dotype(
        dtt, "DOT_Origin", "ORG",
        [
            ("DA", {"name": "orCat", "bType": "Enum", "type": "ET_Origin", "fc": "CO"}),
            ("DA", {"name": "orIdent", "bType": "Octet64", "fc": "CO"})
        ]
    )

    _add_dotype(
        dtt, "DOT_MV", "MV",
        [("SDO", {"name": "mag", "type": "DOT_AnalogueValue"})]
    )

    _add_dotype(
        dtt, "DOT_AnalogueValue", "ASG",
        [("DA", {"name": "f", "bType": "FLOAT32", "fc": "MX"})]
    )

    _add_dotype(
        dtt, "DOT_SPS", "SPS",
        [("DA", {"name": "general", "bType": "BOOLEAN", "fc": "ST", "dchg": "true"})]
    )

    # Enumerações
    et = _sub(dtt, "EnumType", id="ET_CtlModel")
    for ord_, value in enumerate((
        "status-only",
        "direct-with-normal-security",
        "sbo-with-normal-security",
        "direct-with-enhanced-security",
        "sbo-with-enhanced-security"
    )):
        _sub(et, "EnumVal", ord=ord_).text = value

    et = _sub(dtt, "EnumType", id="ET_Origin")
    for ord_, value in enumerate((
        "not-supported",
        "bay-control",
        "station-control",
        "remote-control",
        "automatic-bay",
        "automatic-station",
        "automatic-remote",
        "maintenance",
        "process"
    )):
        _sub(et, "EnumVal", ord=ord_).text = value

    _validate_references(root)

    tree = ET.ElementTree(root)
    try:
        ET.indent(tree, space="  ")
    except AttributeError:
        pass

    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    tree.write(str(output), encoding="utf-8", xml_declaration=True)
    ET.parse(str(output))
    return str(output)