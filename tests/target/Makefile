# Keep these workload sources readable without checking out any dependencies.
NAME = vdot_$(MODE)
SRCS = $(MODE).c $(MODE)_asm.S
DST_DIR = $(VDOT_OUT)/obj/$(MODE)
BINARY = $(VDOT_OUT)/images/$(MODE)
include $(AM_HOME)/Makefile.app
CFLAGS += -march=rv64gcv_zicsr_zifencei -fno-tree-vectorize
ASFLAGS += -march=rv64gcv_zicsr_zifencei
