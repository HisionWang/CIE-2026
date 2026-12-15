NAME = digits
SRCS = main.c vector.S
DST_DIR = $(VDOT_OUT)/obj
BINARY = $(VDOT_OUT)/digits
include $(AM_HOME)/Makefile.app
CFLAGS += -march=rv64gcv_zicsr_zifencei -fno-tree-vectorize -I$(VDOT_OUT)
ASFLAGS += -march=rv64gcv_zicsr_zifencei -I$(VDOT_OUT)
