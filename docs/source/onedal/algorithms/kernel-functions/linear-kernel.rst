.. Copyright 2020 Intel Corporation
..
.. Licensed under the Apache License, Version 2.0 (the "License");
.. you may not use this file except in compliance with the License.
.. You may obtain a copy of the License at
..
..     http://www.apache.org/licenses/LICENSE-2.0
..
.. Unless required by applicable law or agreed to in writing, software
.. distributed under the License is distributed on an "AS IS" BASIS,
.. WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
.. See the License for the specific language governing permissions and
.. limitations under the License.

.. default-domain:: cpp

.. _alg_linear_kernel:

=============
Linear kernel
=============

.. include::  ../../../includes/kernel-functions/linear-kernel-introduction.rst

------------------------
Mathematical formulation
------------------------

.. _linear_kernel_c_math:

Computing
---------

Given a set :math:`X` of :math:`n` feature vectors :math:`x_1 = (x_{11}, \ldots, x_{1p}),
\ldots, x_n = (x_{n1}, \ldots, x_{np})` of dimension :math:`p` and a set :math:`Y` of :math:`m`
feature vectors :math:`y_1 = (y_{11}, \ldots, y_{1p}), \ldots, y_m = (y_{m1}, \ldots, y_{mp})`,
the problem is to compute the linear kernel function :math:`K(x_i, y_i)` for
any pair of input vectors:

.. math::
    K(x_i, y_i) = k {X_i}^T y_i + b

.. _linear_kernel_c_math_dense:

Computation method: *dense*
---------------------------
The method computes the linear kernel function :math:`Z=K(X, Y), Z \in \mathbb{R}^{n \times m}` for
dense :math:`X` and :math:`Y` matrices.

Adaptive BF16 on CPU
--------------------

The experimental :ref:`adaptive-bf16` mode can accelerate dense FP32
linear kernels with at least 1024 by 256 output entries and 64 through
16384 features. An identical contiguous row-major input buffer with the
same dimensions can be packed once per call and charged once to the
preparation budget.

With two rounding residuals, adaptive BF16 uses three products and
omits the residual-residual product. This path requires at least
2048 by 1024 output entries, 512 features, 2 MiB of L2 and a known
worker count. It also requires one full output region per worker. A
region is 256 by 1024 entries or 256 by 512 with at least 1024 features.
For example, a 2048 by 1024 output with 784 features qualifies with up
to eight workers. Two-residual inputs use FP32 when this threshold is
missed. A single residual can still use two products. Very small
kernel scales use FP32 to avoid underflow when compensating for
normalized byte inputs.

---------------------
Programming Interface
---------------------

Refer to :ref:`API Reference: Linear kernel <api_linear_kernel>`.