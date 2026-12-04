#ifndef _AICWF_DEBUG_H
#define _AICWF_DEBUG_H

#include "../aicwf_log.h"

extern int aicwf_dbg_level;
#define AICWF_LOG_MASK aicwf_dbg_level

void rwnx_data_dump(char* tag, void* data, unsigned long len);

#endif /* _AICWF_DEBUG_H */
