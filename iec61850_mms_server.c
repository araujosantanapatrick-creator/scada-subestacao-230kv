/* -*- coding: utf-8 -*-
 * Servidor IEC 61850 MMS (libiec61850) para Subestacao 230kV
 * Copyright (C) 2026 Patrick Araujo Santana
 * Licenca: GPLv3
 */

#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif

#include <winsock2.h>
#include <ws2tcpip.h>

#include "iec61850_server.h"
#include "iec61850_dynamic_model.h"
#include "hal_thread.h"
#include "hal_time.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdbool.h>
#include <stdint.h>
#include <limits.h>
#include <errno.h>

#define UDP_BRIDGE_HOST   "127.0.0.1"
#define UDP_C_SERVER_PORT 50102
#define UDP_PY_CMD_PORT   50103
#define MMS_REPORT_BUFFER_SIZE 200000

typedef struct {
    int pos_52l1;
    int pos_52l2;
    int sw_89bp;
    int sw_89t1;
    bool trip_81u;
    bool trip_81o;
    float hz;
    float kv;
    float amp;
    bool dirty;
    uint32_t ack_seq;
    bool ack_received;
    bool ack_accepted;
} SubstationState;

static SubstationState g_state = {
    .pos_52l1 = 2, .pos_52l2 = 1, .sw_89bp = 0, .sw_89t1 = 0,
    .trip_81u = false, .trip_81o = false,
    .hz = 60.0f, .kv = 230.0f, .amp = 180.0f,
    .dirty = true, .ack_seq = 0, .ack_received = false,
    .ack_accepted = false
};

static Semaphore g_state_lock = NULL;
static volatile bool g_running = true;
static IedServer g_ied_server = NULL;
static IedModel* g_ied_model = NULL;
static uint32_t g_cmd_seq = 0;

static DataAttribute* g_da_xcbr1_pos = NULL;
static DataAttribute* g_da_xcbr1_q = NULL;
static DataAttribute* g_da_xcbr1_t = NULL;
static DataAttribute* g_da_xcbr1_ctlmodel = NULL;
static DataAttribute* g_da_xcbr2_pos = NULL;
static DataAttribute* g_da_xcbr2_q = NULL;
static DataAttribute* g_da_xcbr2_t = NULL;
static DataAttribute* g_da_xcbr2_ctlmodel = NULL;
static DataAttribute* g_da_xswi1_pos = NULL;
static DataAttribute* g_da_xswi1_q = NULL;
static DataAttribute* g_da_xswi1_t = NULL;
static DataAttribute* g_da_xswi1_ctlmodel = NULL;
static DataAttribute* g_da_xswi2_pos = NULL;
static DataAttribute* g_da_xswi2_q = NULL;
static DataAttribute* g_da_xswi2_t = NULL;
static DataAttribute* g_da_xswi2_ctlmodel = NULL;
static DataAttribute* g_da_mmxu1_hz = NULL;
static DataAttribute* g_da_mmxu1_v = NULL;
static DataAttribute* g_da_mmxu1_a = NULL;
static DataAttribute* g_da_ptuf1_op = NULL;
static DataAttribute* g_da_ptof1_op = NULL;

static SOCKET g_udp_sock = INVALID_SOCKET;
static struct sockaddr_in g_py_addr;

static bool send_operate_to_python(const char* bay, bool close_cmd, uint32_t seq)
{
    if (g_udp_sock == INVALID_SOCKET)
        return false;

    char buf[256];
    int len = snprintf(buf, sizeof(buf),
        "{\"cmd\":\"OPERATE\",\"bay\":\"%s\",\"close\":%s,\"ctlVal\":%d,\"seq\":%u}\n",
        bay ? bay : "52L1", close_cmd ? "true" : "false",
        close_cmd ? 2 : 1, (unsigned int)seq);

    if (len <= 0 || len >= (int)sizeof(buf))
        return false;

    int sent = sendto(g_udp_sock, buf, len, 0,
        (struct sockaddr*)&g_py_addr, sizeof(g_py_addr));
    return (sent == len);
}

static bool wait_python_operate_confirm(uint32_t seq, bool close_cmd,
    const char* bay, int timeout_ms)
{
    int elapsed = 0;
    int target_pos = close_cmd ? 2 : 1;

    while (elapsed < timeout_ms && g_running) {
        Semaphore_wait(g_state_lock);
        bool got_ack = (g_state.ack_received && g_state.ack_seq == seq);
        bool accepted = g_state.ack_accepted;
        int current_pos;
        if (bay && strcmp(bay, "52L2") == 0)
            current_pos = g_state.pos_52l2;
        else if (bay && strcmp(bay, "89BP") == 0)
            current_pos = g_state.sw_89bp;
        else if (bay && strcmp(bay, "89T1") == 0)
            current_pos = g_state.sw_89t1;
        else
            current_pos = g_state.pos_52l1;
        int expected_pos = (bay &&
            (strcmp(bay, "89BP") == 0 || strcmp(bay, "89T1") == 0))
            ? (close_cmd ? 1 : 0) : target_pos;
        Semaphore_post(g_state_lock);

        if (got_ack) {
            if (!accepted)
                return false;
            if (current_pos == expected_pos)
                return true;
        }
        Thread_sleep(20);
        elapsed += 20;
    }
    return false;
}

static ControlHandlerResult control_handler_xcbr1(ControlAction action,
    void* parameter, MmsValue* value, bool test)
{
    (void)action;
    (void)test;
    const char* bay = parameter ? (const char*)parameter : "52L1";

    if (!value)
        return CONTROL_RESULT_FAILED;

    int32_t raw = -1;
    MmsType value_type = MmsValue_getType(value);

    if (value_type == MMS_INTEGER)
        raw = MmsValue_toInt32(value);
    else if (value_type == MMS_BIT_STRING &&
        MmsValue_getBitStringSize(value) == 2)
        raw = (int32_t)MmsValue_getBitStringAsIntegerBigEndian(value);
    else
        return CONTROL_RESULT_FAILED;

    bool close_cmd;
    if (raw == 1)
        close_cmd = false;
    else if (raw == 2)
        close_cmd = true;
    else
        return CONTROL_RESULT_FAILED;

    uint32_t seq = ++g_cmd_seq;

    Semaphore_wait(g_state_lock);
    g_state.ack_seq = seq;
    g_state.ack_received = false;
    g_state.ack_accepted = false;
    Semaphore_post(g_state_lock);

    if (!send_operate_to_python(bay, close_cmd, seq))
        return CONTROL_RESULT_FAILED;

    if (!wait_python_operate_confirm(seq, close_cmd, bay, 1500))
        return CONTROL_RESULT_FAILED;

    return CONTROL_RESULT_OK;
}

static CheckHandlerResult check_handler_xcbr1(ControlAction action,
    void* parameter, MmsValue* ctlVal, bool test, bool interlockCheck)
{
    (void)action;
    (void)parameter;
    (void)test;

    if (interlockCheck) {
        bool close_requested = false;

        if (ctlVal && MmsValue_getType(ctlVal) == MMS_INTEGER)
            close_requested = (MmsValue_toInt32(ctlVal) == 2);
        else if (ctlVal && MmsValue_getType(ctlVal) == MMS_BIT_STRING &&
            MmsValue_getBitStringSize(ctlVal) == 2)
            close_requested =
                (MmsValue_getBitStringAsIntegerBigEndian(ctlVal) == 2);
        else if (ctlVal && MmsValue_getType(ctlVal) == MMS_BOOLEAN)
            close_requested = MmsValue_getBoolean(ctlVal);

        Semaphore_wait(g_state_lock);
        int t1 = g_state.sw_89t1;
        Semaphore_post(g_state_lock);

        if (close_requested && t1 != 0)
            return CONTROL_OBJECT_ACCESS_DENIED;
    }
    return CONTROL_ACCEPTED;
}

static bool parse_json_int(const char* json, const char* key, int* out_val)
{
    char pattern[64];
    snprintf(pattern, sizeof(pattern), "\"%s\":", key);
    const char* p = strstr(json, pattern);
    if (!p)
        return false;

    p += strlen(pattern);
    while (*p == ' ' || *p == '\t')
        p++;
    if (*p == '\0')
        return false;

    char* endptr = NULL;
    errno = 0;
    long v = strtol(p, &endptr, 10);
    if (endptr == p || errno == ERANGE || v < INT_MIN || v > INT_MAX)
        return false;

    *out_val = (int)v;
    return true;
}

static bool parse_json_uint(const char* json, const char* key,
    uint32_t* out_val)
{
    char pattern[64];
    snprintf(pattern, sizeof(pattern), "\"%s\":", key);
    const char* p = strstr(json, pattern);
    if (!p)
        return false;

    p += strlen(pattern);
    while (*p == ' ' || *p == '\t')
        p++;
    if (*p == '\0')
        return false;

    if (*p == '-')
        return false;

    char* endptr = NULL;
    errno = 0;
    unsigned long v = strtoul(p, &endptr, 10);
    if (endptr == p || errno == ERANGE || v > UINT32_MAX)
        return false;

    *out_val = (uint32_t)v;
    return true;
}

static bool parse_json_float(const char* json, const char* key,
    float* out_val)
{
    char pattern[64];
    snprintf(pattern, sizeof(pattern), "\"%s\":", key);
    const char* p = strstr(json, pattern);
    if (!p)
        return false;

    p += strlen(pattern);
    while (*p == ' ' || *p == '\t')
        p++;
    if (*p == '\0')
        return false;

    char* endptr = NULL;
    errno = 0;
    float parsed = strtof(p, &endptr);
    if (endptr == p || errno == ERANGE)
        return false;

    *out_val = parsed;
    return true;
}

static void apply_json_update(const char* line)
{
    if (!line || !*line)
        return;

    int iv = 0;
    float fv = 0.0f;
    uint32_t seq = 0;

    Semaphore_wait(g_state_lock);

    if (strstr(line, "\"ack\":") != NULL) {
        printf("[UDP-ACK] %s\n", line);
        fflush(stdout);

        bool accepted = true;
        if (strstr(line, "\"ack\":false") != NULL ||
            strstr(line, "\"ok\":false") != NULL ||
            strstr(line, "\"status\":\"rejected\"") != NULL)
            accepted = false;

        if (parse_json_uint(line, "seq", &seq))
            g_state.ack_seq = seq;
        else
            g_state.ack_seq = g_cmd_seq;

        g_state.ack_received = true;
        g_state.ack_accepted = accepted;
    }

    if (parse_json_int(line, "52L1", &iv)) {
        g_state.pos_52l1 = (iv == 2) ? 2 : ((iv == 0) ? 0 : 1);
        g_state.dirty = true;
    }
    if (parse_json_int(line, "52L2", &iv)) {
        g_state.pos_52l2 = (iv == 2) ? 2 : ((iv == 0) ? 0 : 1);
        g_state.dirty = true;
        printf("[UDP-52L2] iv=%d -> pos_52l2=%d\n", iv, g_state.pos_52l2);
        fflush(stdout);
    }
    if (parse_json_int(line, "89BP", &iv)) {
        g_state.sw_89bp = (iv != 0) ? 1 : 0;
        g_state.dirty = true;
    }
    if (parse_json_int(line, "89T1", &iv)) {
        g_state.sw_89t1 = (iv != 0) ? 1 : 0;
        g_state.dirty = true;
    }
    if (parse_json_int(line, "81U", &iv)) {
        g_state.trip_81u = (iv != 0);
        g_state.dirty = true;
    }
    if (parse_json_int(line, "81O", &iv)) {
        g_state.trip_81o = (iv != 0);
        g_state.dirty = true;
    }
    if (parse_json_float(line, "hz", &fv)) {
        g_state.hz = fv;
        g_state.dirty = true;
    }
    if (parse_json_float(line, "kv", &fv)) {
        g_state.kv = fv;
        g_state.dirty = true;
    }
    if (parse_json_float(line, "amp", &fv)) {
        g_state.amp = fv;
        g_state.dirty = true;
    }

    Semaphore_post(g_state_lock);
}

static void* udp_bridge_thread(void* arg)
{
    (void)arg;
    char recv_buf[2048];
    char line_acc[4096];
    size_t acc_len = 0;

    while (g_running) {
        struct sockaddr_in from_addr;
        int from_len = sizeof(from_addr);
        int n = recvfrom(g_udp_sock, recv_buf, (int)sizeof(recv_buf) - 1,
            0, (struct sockaddr*)&from_addr, &from_len);

        if (n <= 0) {
            int err = WSAGetLastError();
            if (err == WSAETIMEDOUT || err == WSAEINTR)
                continue;
            Thread_sleep(50);
            continue;
        }

        recv_buf[n] = '\0';
        for (int i = 0; i < n; i++) {
            char ch = recv_buf[i];
            if (ch == '\n' || ch == '\r') {
                if (acc_len > 0) {
                    line_acc[acc_len] = '\0';
                    apply_json_update(line_acc);
                    acc_len = 0;
                }
            }
            else if (acc_len + 1 < sizeof(line_acc))
                line_acc[acc_len++] = ch;
            else
                acc_len = 0;
        }
    }

    if (acc_len > 0) {
        line_acc[acc_len] = '\0';
        apply_json_update(line_acc);
    }
    return NULL;
}

static void create_dpc_control_structure(DataObject* pos_do)
{
    DataObject* oper = DataObject_create("Oper", (ModelNode*)pos_do, 0);
    DataAttribute_create("ctlVal", (ModelNode*)oper,
        IEC61850_CODEDENUM, IEC61850_FC_CO, 0, 0, 0);

    DataObject* origin = DataObject_create("origin", (ModelNode*)oper, 0);
    DataAttribute_create("orCat", (ModelNode*)origin,
        IEC61850_ENUMERATED, IEC61850_FC_CO, 0, 0, 0);
    DataAttribute_create("orIdent", (ModelNode*)origin,
        IEC61850_OCTET_STRING_64, IEC61850_FC_CO, 0, 0, 0);

    DataAttribute_create("ctlNum", (ModelNode*)oper,
        IEC61850_INT8U, IEC61850_FC_CO, 0, 0, 0);
    DataAttribute_create("T", (ModelNode*)oper,
        IEC61850_TIMESTAMP, IEC61850_FC_CO, 0, 0, 0);
    DataAttribute_create("Test", (ModelNode*)oper,
        IEC61850_BOOLEAN, IEC61850_FC_CO, 0, 0, 0);
    DataAttribute_create("Check", (ModelNode*)oper,
        IEC61850_CHECK, IEC61850_FC_CO, 0, 0, 0);
}

static DataAttribute* create_analog_mag_f(LogicalNode* ln,
    const char* do_name)
{
    DataObject* analog_do = DataObject_create(do_name, (ModelNode*)ln, 0);
    DataObject* mag_do = DataObject_create("mag", (ModelNode*)analog_do, 0);
    return DataAttribute_create("f", (ModelNode*)mag_do,
        IEC61850_FLOAT32, IEC61850_FC_MX,
        TRG_OPT_DATA_CHANGED, 0, 0);
}

static bool add_dataset_entry(DataSet* ds, const char* variable)
{
    if (!DataSetEntry_create(ds, variable, -1, NULL)) {
        fprintf(stderr, "[MMS][ERRO] Falha ao adicionar membro: %s\n",
            variable);
        return false;
    }
    return true;
}

static IedModel* build_substation_model(void)
{
    IedModel* model = IedModel_create("E230kV_Substation");
    LogicalDevice* ld = LogicalDevice_create("Bay_L1_TR1", model);
    LogicalNode* lln0 = LogicalNode_create("LLN0", ld);

    LogicalNode* xcbr1 = LogicalNode_create("XCBR1", ld);
    DataObject* xcbr1_pos = DataObject_create("Pos", (ModelNode*)xcbr1, 0);
    g_da_xcbr1_pos = DataAttribute_create("stVal",
        (ModelNode*)xcbr1_pos, IEC61850_CODEDENUM, IEC61850_FC_ST,
        TRG_OPT_DATA_CHANGED, 0, 0);
    g_da_xcbr1_q = DataAttribute_create("q", (ModelNode*)xcbr1_pos,
        IEC61850_QUALITY, IEC61850_FC_ST, 0, 0, 0);
    g_da_xcbr1_t = DataAttribute_create("t", (ModelNode*)xcbr1_pos,
        IEC61850_TIMESTAMP, IEC61850_FC_ST, 0, 0, 0);
    g_da_xcbr1_ctlmodel = DataAttribute_create("ctlModel",
        (ModelNode*)xcbr1_pos, IEC61850_ENUMERATED, IEC61850_FC_CF,
        0, 0, 0);
    create_dpc_control_structure(xcbr1_pos);

    LogicalNode* xcbr2 = LogicalNode_create("XCBR2", ld);
    DataObject* xcbr2_pos = DataObject_create("Pos", (ModelNode*)xcbr2, 0);
    g_da_xcbr2_pos = DataAttribute_create("stVal",
        (ModelNode*)xcbr2_pos, IEC61850_CODEDENUM, IEC61850_FC_ST,
        TRG_OPT_DATA_CHANGED, 0, 0);
    g_da_xcbr2_q = DataAttribute_create("q", (ModelNode*)xcbr2_pos,
        IEC61850_QUALITY, IEC61850_FC_ST, 0, 0, 0);
    g_da_xcbr2_t = DataAttribute_create("t", (ModelNode*)xcbr2_pos,
        IEC61850_TIMESTAMP, IEC61850_FC_ST, 0, 0, 0);
    g_da_xcbr2_ctlmodel = DataAttribute_create("ctlModel",
        (ModelNode*)xcbr2_pos, IEC61850_ENUMERATED, IEC61850_FC_CF,
        0, 0, 0);
    create_dpc_control_structure(xcbr2_pos);

    LogicalNode* xswi1 = LogicalNode_create("XSWI1_BP", ld);
    DataObject* xswi1_pos = DataObject_create("Pos", (ModelNode*)xswi1, 0);
    g_da_xswi1_pos = DataAttribute_create("stVal",
        (ModelNode*)xswi1_pos, IEC61850_CODEDENUM, IEC61850_FC_ST,
        TRG_OPT_DATA_CHANGED, 0, 0);
    g_da_xswi1_q = DataAttribute_create("q", (ModelNode*)xswi1_pos,
        IEC61850_QUALITY, IEC61850_FC_ST, 0, 0, 0);
    g_da_xswi1_t = DataAttribute_create("t", (ModelNode*)xswi1_pos,
        IEC61850_TIMESTAMP, IEC61850_FC_ST, 0, 0, 0);
    g_da_xswi1_ctlmodel = DataAttribute_create("ctlModel", (ModelNode*)xswi1_pos,
        IEC61850_ENUMERATED, IEC61850_FC_CF, 0, 0, 0);
    create_dpc_control_structure(xswi1_pos);

    LogicalNode* xswi2 = LogicalNode_create("XSWI2_T1", ld);
    DataObject* xswi2_pos = DataObject_create("Pos", (ModelNode*)xswi2, 0);
    g_da_xswi2_pos = DataAttribute_create("stVal",
        (ModelNode*)xswi2_pos, IEC61850_CODEDENUM, IEC61850_FC_ST,
        TRG_OPT_DATA_CHANGED, 0, 0);
    g_da_xswi2_q = DataAttribute_create("q", (ModelNode*)xswi2_pos,
        IEC61850_QUALITY, IEC61850_FC_ST, 0, 0, 0);
    g_da_xswi2_t = DataAttribute_create("t", (ModelNode*)xswi2_pos,
        IEC61850_TIMESTAMP, IEC61850_FC_ST, 0, 0, 0);
    g_da_xswi2_ctlmodel = DataAttribute_create("ctlModel", (ModelNode*)xswi2_pos,
        IEC61850_ENUMERATED, IEC61850_FC_CF, 0, 0, 0);
    create_dpc_control_structure(xswi2_pos);

    LogicalNode* mmxu1 = LogicalNode_create("MMXU1", ld);
    g_da_mmxu1_hz = create_analog_mag_f(mmxu1, "Hz");
    g_da_mmxu1_v = create_analog_mag_f(mmxu1, "V");
    g_da_mmxu1_a = create_analog_mag_f(mmxu1, "A");

    LogicalNode* ptuf1 = LogicalNode_create("PTUF1", ld);
    DataObject* ptuf1_op = DataObject_create("Op", (ModelNode*)ptuf1, 0);
    g_da_ptuf1_op = DataAttribute_create("general",
        (ModelNode*)ptuf1_op, IEC61850_BOOLEAN, IEC61850_FC_ST,
        TRG_OPT_DATA_CHANGED, 0, 0);

    LogicalNode* ptof1 = LogicalNode_create("PTOF1", ld);
    DataObject* ptof1_op = DataObject_create("Op", (ModelNode*)ptof1, 0);
    g_da_ptof1_op = DataAttribute_create("general",
        (ModelNode*)ptof1_op, IEC61850_BOOLEAN, IEC61850_FC_ST,
        TRG_OPT_DATA_CHANGED, 0, 0);

    DataSet* ds_bay = DataSet_create("dsBay", lln0);
    if (!ds_bay) {
        fprintf(stderr, "[MMS][ERRO] Nao foi possivel criar dsBay.\n");
        return model;
    }

    bool dataset_ok = true;
    dataset_ok &= add_dataset_entry(ds_bay, "XCBR1$ST$Pos$stVal");
    dataset_ok &= add_dataset_entry(ds_bay, "XCBR2$ST$Pos$stVal");
    dataset_ok &= add_dataset_entry(ds_bay, "XSWI1_BP$ST$Pos$stVal");
    dataset_ok &= add_dataset_entry(ds_bay, "XSWI2_T1$ST$Pos$stVal");
    dataset_ok &= add_dataset_entry(ds_bay, "MMXU1$MX$Hz$mag$f");
    dataset_ok &= add_dataset_entry(ds_bay, "MMXU1$MX$V$mag$f");
    dataset_ok &= add_dataset_entry(ds_bay, "MMXU1$MX$A$mag$f");
    dataset_ok &= add_dataset_entry(ds_bay, "PTUF1$ST$Op$general");
    dataset_ok &= add_dataset_entry(ds_bay, "PTOF1$ST$Op$general");

    if (!dataset_ok) {
        fprintf(stderr, "[MMS][ERRO] dsBay incompleto; RCBs nao criados.\n");
        return model;
    }

    uint8_t report_triggers = TRG_OPT_DATA_CHANGED |
        TRG_OPT_INTEGRITY | TRG_OPT_GI;

    uint8_t urcb_options = RPT_OPT_SEQ_NUM |
        RPT_OPT_TIME_STAMP |
        RPT_OPT_REASON_FOR_INCLUSION |
        RPT_OPT_DATA_SET |
        RPT_OPT_DATA_REFERENCE |
        RPT_OPT_CONF_REV;

    uint8_t brcb_options = urcb_options |
        RPT_OPT_BUFFER_OVERFLOW |
        RPT_OPT_ENTRY_ID;

    ReportControlBlock* urcb = ReportControlBlock_create(
        "urcb01", lln0, "urcb01", false, "dsBay", 1,
        report_triggers, urcb_options, 50, 60000);

    ReportControlBlock* brcb = ReportControlBlock_create(
        "brcb01", lln0, "brcb01", true, "dsBay", 1,
        report_triggers, brcb_options, 50, 60000);

    if (!urcb || !brcb) {
        fprintf(stderr, "[MMS][ERRO] Falha ao criar URCB/BRCB.\n");
        return model;
    }

    DataSet* ds_52l2 = DataSet_create("ds52L2", lln0);
    if (!ds_52l2) {
        fprintf(stderr, "[MMS][ERRO] Nao foi possivel criar ds52L2.\n");
        return model;
    }

    bool dataset_52l2_ok = true;
    dataset_52l2_ok &= add_dataset_entry(ds_52l2, "XCBR1$ST$Pos$stVal");
    dataset_52l2_ok &= add_dataset_entry(ds_52l2, "XCBR2$ST$Pos$stVal");
    dataset_52l2_ok &= add_dataset_entry(ds_52l2, "XSWI1_BP$ST$Pos$stVal");
    dataset_52l2_ok &= add_dataset_entry(ds_52l2, "XSWI2_T1$ST$Pos$stVal");
    dataset_52l2_ok &= add_dataset_entry(ds_52l2, "MMXU1$MX$Hz$mag$f");
    dataset_52l2_ok &= add_dataset_entry(ds_52l2, "MMXU1$MX$V$mag$f");
    dataset_52l2_ok &= add_dataset_entry(ds_52l2, "MMXU1$MX$A$mag$f");
    dataset_52l2_ok &= add_dataset_entry(ds_52l2, "PTUF1$ST$Op$general");
    dataset_52l2_ok &= add_dataset_entry(ds_52l2, "PTOF1$ST$Op$general");

    if (!dataset_52l2_ok) {
        fprintf(stderr, "[MMS][ERRO] ds52L2 incompleto; RCBs do 52L2 nao criados.\n");
        return model;
    }

    ReportControlBlock* urcb_52l2 = ReportControlBlock_create(
        "urcb02", lln0, "urcb02", false, "ds52L2", 1,
        report_triggers, urcb_options, 50, 60000);

    ReportControlBlock* brcb_52l2 = ReportControlBlock_create(
        "brcb02", lln0, "brcb02", true, "ds52L2", 1,
        report_triggers, brcb_options, 50, 60000);

    if (!urcb_52l2 || !brcb_52l2) {
        fprintf(stderr, "[MMS][ERRO] Falha ao criar URCB/BRCB do 52L2.\n");
        return model;
    }

    DataSet* ds_89bp = DataSet_create("ds89BP", lln0);
    DataSet* ds_89t1 = DataSet_create("ds89T1", lln0);

    if (!ds_89bp || !ds_89t1 ||
        !add_dataset_entry(ds_89bp, "XSWI1_BP$ST$Pos$stVal") ||
        !add_dataset_entry(ds_89bp, "XSWI1_BP$ST$Pos$q") ||
        !add_dataset_entry(ds_89bp, "XSWI1_BP$ST$Pos$t") ||
        !add_dataset_entry(ds_89t1, "XSWI2_T1$ST$Pos$stVal") ||
        !add_dataset_entry(ds_89t1, "XSWI2_T1$ST$Pos$q") ||
        !add_dataset_entry(ds_89t1, "XSWI2_T1$ST$Pos$t")) {
        fprintf(stderr, "[MMS][ERRO] Falha ao criar DataSets ds89BP/ds89T1.\n");
        return model;
    }

    ReportControlBlock* urcb_89bp = ReportControlBlock_create(
        "urcb03", lln0, "urcb03", false, "ds89BP", 1,
        report_triggers, urcb_options, 50, 60000);

    ReportControlBlock* brcb_89bp = ReportControlBlock_create(
        "brcb03", lln0, "brcb03", true, "ds89BP", 1,
        report_triggers, brcb_options, 50, 60000);

    ReportControlBlock* urcb_89t1 = ReportControlBlock_create(
        "urcb04", lln0, "urcb04", false, "ds89T1", 1,
        report_triggers, urcb_options, 50, 60000);

    ReportControlBlock* brcb_89t1 = ReportControlBlock_create(
        "brcb04", lln0, "brcb04", true, "ds89T1", 1,
        report_triggers, brcb_options, 50, 60000);

    if (!urcb_89bp || !brcb_89bp || !urcb_89t1 || !brcb_89t1) {
        fprintf(stderr, "[MMS][ERRO] Falha ao criar URCB/BRCB das seccionadoras.\n");
        return model;
    }

    printf("[MMS] DataSet dsBay: %d membros.\n", DataSet_getSize(ds_bay));
    printf("[MMS] URCB urcb01 e BRCB brcb01 criados para 52L1.\n");
    printf("[MMS] DataSet ds52L2: %d membros (conjunto original restaurado).\n", DataSet_getSize(ds_52l2));
    printf("[MMS] URCB urcb02 e BRCB brcb02 criados para 52L2.\n");
    printf("[MMS] DataSet ds89BP: %d membro; URCB urcb03 e BRCB brcb03 criados para 89BP.\n", DataSet_getSize(ds_89bp));
    printf("[MMS] DataSet ds89T1: %d membro; URCB urcb04 e BRCB brcb04 criados para 89T1.\n", DataSet_getSize(ds_89t1));
    return model;
}

static IedServer create_configured_ied_server(IedModel* model)
{
    IedServerConfig config = IedServerConfig_create();
    if (!config) {
        fprintf(stderr, "[MMS][ERRO] Falha ao criar IedServerConfig.\n");
        return NULL;
    }

    IedServerConfig_setReportBufferSize(config, MMS_REPORT_BUFFER_SIZE);
    IedServerConfig_setReportBufferSizeForURCBs(config, MMS_REPORT_BUFFER_SIZE);

    IedServer server = IedServer_createWithConfig(model, NULL, config);
    IedServerConfig_destroy(config);

    if (!server)
        fprintf(stderr, "[MMS][ERRO] IedServer_createWithConfig falhou.\n");

    return server;
}

static void sync_model_values(IedServer server)
{
    Semaphore_wait(g_state_lock);
    if (!g_state.dirty) {
        Semaphore_post(g_state_lock);
        return;
    }

    int pos_52l1 = g_state.pos_52l1;
    int pos_52l2 = g_state.pos_52l2;
    bool bp_closed = (g_state.sw_89bp != 0);
    bool t1_closed = (g_state.sw_89t1 != 0);
    float hz = g_state.hz;
    float kv = g_state.kv;
    float amp = g_state.amp;
    bool u81 = g_state.trip_81u;
    bool o81 = g_state.trip_81o;
    g_state.dirty = false;
    Semaphore_post(g_state_lock);

    uint64_t now_ms = Hal_getTimeInMs();
    Timestamp ts;
    Timestamp_clearFlags(&ts);
    Timestamp_setTimeInMilliseconds(&ts, now_ms);

    Quality q = QUALITY_VALIDITY_GOOD;

    IedServer_lockDataModel(server);

    if (g_da_xcbr1_pos) {
        Dbpos db_pos = DBPOS_OFF;
        if (pos_52l1 == 2)
            db_pos = DBPOS_ON;
        else if (pos_52l1 == 0)
            db_pos = DBPOS_INTERMEDIATE_STATE;
        IedServer_updateDbposValue(server, g_da_xcbr1_pos, db_pos);
    }
    if (g_da_xcbr2_pos) {
        Dbpos db_pos_52l2 = DBPOS_OFF;
        if (pos_52l2 == 2)
            db_pos_52l2 = DBPOS_ON;
        else if (pos_52l2 == 0)
            db_pos_52l2 = DBPOS_INTERMEDIATE_STATE;
        IedServer_updateDbposValue(server, g_da_xcbr2_pos, db_pos_52l2);
    }
    if (g_da_xcbr2_q)
        IedServer_updateQuality(server, g_da_xcbr2_q, q);
    if (g_da_xcbr2_t)
        IedServer_updateTimestampAttributeValue(server, g_da_xcbr2_t, &ts);
    if (g_da_xcbr1_q)
        IedServer_updateQuality(server, g_da_xcbr1_q, q);
    if (g_da_xcbr1_t)
        IedServer_updateTimestampAttributeValue(server, g_da_xcbr1_t, &ts);
    if (g_da_xswi1_pos)
        IedServer_updateDbposValue(server, g_da_xswi1_pos,
            bp_closed ? DBPOS_ON : DBPOS_OFF);
    if (g_da_xswi1_q)
        IedServer_updateQuality(server, g_da_xswi1_q, q);
    if (g_da_xswi1_t)
        IedServer_updateTimestampAttributeValue(server, g_da_xswi1_t, &ts);
    if (g_da_xswi2_pos)
        IedServer_updateDbposValue(server, g_da_xswi2_pos,
            t1_closed ? DBPOS_ON : DBPOS_OFF);
    if (g_da_xswi2_q)
        IedServer_updateQuality(server, g_da_xswi2_q, q);
    if (g_da_xswi2_t)
        IedServer_updateTimestampAttributeValue(server, g_da_xswi2_t, &ts);
    if (g_da_mmxu1_hz)
        IedServer_updateFloatAttributeValue(server, g_da_mmxu1_hz, hz);
    if (g_da_mmxu1_v)
        IedServer_updateFloatAttributeValue(server, g_da_mmxu1_v, kv);
    if (g_da_mmxu1_a)
        IedServer_updateFloatAttributeValue(server, g_da_mmxu1_a, amp);
    if (g_da_ptuf1_op)
        IedServer_updateBooleanAttributeValue(server, g_da_ptuf1_op, u81);
    if (g_da_ptof1_op)
        IedServer_updateBooleanAttributeValue(server, g_da_ptof1_op, o81);

    IedServer_unlockDataModel(server);
}

static bool configure_and_start_server(IedServer server,
    const char* ip, int port)
{
    if (!server)
        return false;

    DataObject* xcbr1_pos = (DataObject*)
        IedModel_getModelNodeByObjectReference(g_ied_model,
            "E230kV_SubstationBay_L1_TR1/XCBR1.Pos");

    if (!xcbr1_pos) {
        fprintf(stderr,
            "[ERRO] Objeto XCBR1.Pos nao encontrado no modelo IEC 61850.\n");
        return false;
    }

    DataObject* xcbr2_pos = (DataObject*)
        IedModel_getModelNodeByObjectReference(g_ied_model,
            "E230kV_SubstationBay_L1_TR1/XCBR2.Pos");

    if (!xcbr2_pos) {
        fprintf(stderr,
            "[ERRO] Objeto XCBR2.Pos nao encontrado no modelo IEC 61850.\n");
        return false;
    }

    IedServer_updateCtlModel(server, xcbr1_pos, CONTROL_MODEL_DIRECT_NORMAL);
    IedServer_setPerformCheckHandler(server, xcbr1_pos,
        check_handler_xcbr1, (void*)"52L1");
    IedServer_setControlHandler(server, xcbr1_pos,
        control_handler_xcbr1, (void*)"52L1");

    if (!g_da_xcbr2_ctlmodel) {
        fprintf(stderr,
            "[ERRO] Atributo XCBR2.Pos.ctlModel nao foi criado no modelo IEC 61850.\n");
        return false;
    }

    IedServer_updateCtlModel(server, xcbr2_pos, CONTROL_MODEL_DIRECT_NORMAL);
    IedServer_setPerformCheckHandler(server, xcbr2_pos,
        check_handler_xcbr1, (void*)"52L2");
    IedServer_setControlHandler(server, xcbr2_pos,
        control_handler_xcbr1, (void*)"52L2");

    DataObject* xswi1_pos = (DataObject*)
        IedModel_getModelNodeByObjectReference(g_ied_model,
            "E230kV_SubstationBay_L1_TR1/XSWI1_BP.Pos");
    DataObject* xswi2_pos = (DataObject*)
        IedModel_getModelNodeByObjectReference(g_ied_model,
            "E230kV_SubstationBay_L1_TR1/XSWI2_T1.Pos");

    if (!xswi1_pos || !xswi2_pos ||
        !g_da_xswi1_ctlmodel || !g_da_xswi2_ctlmodel) {
        fprintf(stderr, "[ERRO] Objetos/ctlModel das seccionadoras nao encontrados.\n");
        return false;
    }

    IedServer_updateCtlModel(server, xswi1_pos, CONTROL_MODEL_DIRECT_NORMAL);
    IedServer_setPerformCheckHandler(server, xswi1_pos,
        check_handler_xcbr1, (void*)"89BP");
    IedServer_setControlHandler(server, xswi1_pos,
        control_handler_xcbr1, (void*)"89BP");

    IedServer_updateCtlModel(server, xswi2_pos, CONTROL_MODEL_DIRECT_NORMAL);
    IedServer_setPerformCheckHandler(server, xswi2_pos,
        check_handler_xcbr1, (void*)"89T1");
    IedServer_setControlHandler(server, xswi2_pos,
        control_handler_xcbr1, (void*)"89T1");

    if (ip && ip[0] != '\0' && strcmp(ip, "0.0.0.0") != 0)
        IedServer_setLocalIpAddress(server, ip);

    Semaphore_wait(g_state_lock);
    g_state.dirty = true;
    Semaphore_post(g_state_lock);
    sync_model_values(server);

    IedServer_start(server, port);
    return IedServer_isRunning(server);
}

int main(int argc, char** argv)
{
    const char* bind_ip = (argc > 1 && argv[1][0] != '\0')
        ? argv[1] : NULL;
    const char* active_ip = bind_ip;
    int active_port = 102;

    WSADATA wsa_data;
    if (WSAStartup(MAKEWORD(2, 2), &wsa_data) != 0) {
        fprintf(stderr, "Falha ao inicializar Winsock.\n");
        return 1;
    }

    if (!bind_ip || strcmp(bind_ip, "0.0.0.0") == 0 ||
        strcmp(bind_ip, "127.0.0.1") == 0) {
        fprintf(stderr,
            "Endereco IPv4 de escuta ausente ou invalido. Informe o IP atribuido a interface selecionada.\n");
        WSACleanup();
        return 1;
    }

    struct in_addr parsed_bind_ip;
    if (InetPtonA(AF_INET, bind_ip, &parsed_bind_ip) != 1) {
        fprintf(stderr, "Endereco IPv4 invalido: %s\n", bind_ip);
        WSACleanup();
        return 1;
    }

    g_state_lock = Semaphore_create(1);
    if (!g_state_lock) {
        fprintf(stderr, "Falha ao criar semaforo de estado.\n");
        WSACleanup();
        return 1;
    }

    int udp_bind_error = 0;
    g_udp_sock = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
    if (g_udp_sock != INVALID_SOCKET) {
        BOOL reuse = TRUE;
        setsockopt(g_udp_sock, SOL_SOCKET, SO_REUSEADDR,
            (const char*)&reuse, sizeof(reuse));
        DWORD timeout_ms = 250;
        setsockopt(g_udp_sock, SOL_SOCKET, SO_RCVTIMEO,
            (const char*)&timeout_ms, sizeof(timeout_ms));

        struct sockaddr_in local_addr;
        memset(&local_addr, 0, sizeof(local_addr));
        local_addr.sin_family = AF_INET;
        local_addr.sin_port = htons(UDP_C_SERVER_PORT);
        inet_pton(AF_INET, UDP_BRIDGE_HOST, &local_addr.sin_addr);

        if (bind(g_udp_sock, (struct sockaddr*)&local_addr,
            sizeof(local_addr)) == SOCKET_ERROR) {
            udp_bind_error = WSAGetLastError();
            closesocket(g_udp_sock);
            g_udp_sock = INVALID_SOCKET;
        }
    }
    else
        udp_bind_error = WSAGetLastError();

    if (g_udp_sock == INVALID_SOCKET) {
        fprintf(stderr,
            "Falha ao abrir socket UDP da ponte em 127.0.0.1:%d (erro Winsock %d).\n",
            UDP_C_SERVER_PORT, udp_bind_error);
        Semaphore_destroy(g_state_lock);
        WSACleanup();
        return 1;
    }

    memset(&g_py_addr, 0, sizeof(g_py_addr));
    g_py_addr.sin_family = AF_INET;
    g_py_addr.sin_port = htons(UDP_PY_CMD_PORT);
    inet_pton(AF_INET, UDP_BRIDGE_HOST, &g_py_addr.sin_addr);

    g_ied_model = build_substation_model();
    if (!g_ied_model) {
        fprintf(stderr, "Falha ao construir modelo IEC 61850.\n");
        closesocket(g_udp_sock);
        Semaphore_destroy(g_state_lock);
        WSACleanup();
        return 1;
    }

    g_ied_server = create_configured_ied_server(g_ied_model);

    if (!g_ied_server) {
        IedModel_destroy(g_ied_model);
        closesocket(g_udp_sock);
        Semaphore_destroy(g_state_lock);
        WSACleanup();
        return 1;
    }

    if (!configure_and_start_server(g_ied_server, bind_ip, 102)) {
        IedServer_stop(g_ied_server);
        IedServer_destroy(g_ied_server);
        g_ied_server = NULL;

        g_ied_server = create_configured_ied_server(g_ied_model);
        active_ip = bind_ip;
        active_port = 10102;

        if (!configure_and_start_server(g_ied_server,
            active_ip, active_port)) {
            fprintf(stderr,
                "Falha ao iniciar IedServer em %s nas portas 102 e 10102.\n",
                bind_ip);
            if (g_ied_server)
                IedServer_destroy(g_ied_server);
            IedModel_destroy(g_ied_model);
            closesocket(g_udp_sock);
            Semaphore_destroy(g_state_lock);
            WSACleanup();
            return 1;
        }
    }

    printf("Servidor IEC 61850 MMS iniciado (bind=%s, porta=%d).\n",
        active_ip, active_port);
    fflush(stdout);

    Thread udp_th = NULL;
    if (g_udp_sock != INVALID_SOCKET) {
        udp_th = Thread_create(udp_bridge_thread, NULL, false);
        if (udp_th)
            Thread_start(udp_th);
    }

    while (g_running && IedServer_isRunning(g_ied_server)) {
        sync_model_values(g_ied_server);
        Thread_sleep(100);
    }

    g_running = false;
    if (udp_th) {
        Thread_sleep(300);
        Thread_destroy(udp_th);
    }
    if (g_udp_sock != INVALID_SOCKET) {
        closesocket(g_udp_sock);
        g_udp_sock = INVALID_SOCKET;
    }

    if (g_ied_server) {
        IedServer_stop(g_ied_server);
        IedServer_destroy(g_ied_server);
    }
    IedModel_destroy(g_ied_model);
    Semaphore_destroy(g_state_lock);
    WSACleanup();
    return 0;
}