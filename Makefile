# Build both OpenMP and MPI bot-network detectors with -O3.
# Works on Linux/WSL (g++, OpenMPI mpic++) and Windows (w64devkit g++, MS-MPI SDK).

CXXFLAGS := -O3 -std=c++17 -Wall -Wextra

ifeq ($(OS),Windows_NT)
  ifneq ($(wildcard D:/w64devkit/bin/g++.exe),)
    CXX := D:/w64devkit/bin/g++.exe
  else
    CXX := g++
  endif
  MSMPI_INC_DIR := $(subst \,/,$(MSMPI_INC))
  MSMPI_LIB_DIR := $(subst \,/,$(MSMPI_LIB64))
  ifeq ($(MSMPI_INC_DIR),)
    MSMPI_INC_DIR := D:/MPI SDK/Include
  endif
  ifeq ($(MSMPI_LIB_DIR),)
    MSMPI_LIB_DIR := D:/MPI SDK/Lib/x64
  endif
  EXE := .exe
  MPI_CMD := "$(CXX)" $(CXXFLAGS) -I"$(MSMPI_INC_DIR)" -I"$(MSMPI_INC_DIR)/x64" bots_mpi.cpp -L"$(MSMPI_LIB_DIR)" -lmsmpi -o bots_mpi$(EXE)
  RM := rm -f
else
  CXX := g++
  MPICXX := mpic++
  EXE :=
  MPI_CMD := $(MPICXX) $(CXXFLAGS) bots_mpi.cpp -o bots_mpi$(EXE)
  RM := rm -f
endif

.PHONY: all clean

all: bots_omp$(EXE) bots_mpi$(EXE)

bots_omp$(EXE): bots_omp.cpp common.hpp
	"$(CXX)" $(CXXFLAGS) -fopenmp bots_omp.cpp -o bots_omp$(EXE)

bots_mpi$(EXE): bots_mpi.cpp common.hpp
	$(MPI_CMD)

clean:
	$(RM) bots_omp bots_omp.exe bots_mpi bots_mpi.exe
