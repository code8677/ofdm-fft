// =============================================================================
// Module: complex_add_sub
// Description:
//   Full-precision signed complex addition and subtraction with 1 guard bit
//   (outputs are DATA_W + 1 bits signed, so intermediate overflow is impossible).
//
//     sum  = a + b  = (a_re + b_re) + j*(a_im + b_im)
//     diff = a - b  = (a_re - b_re) + j*(a_im - b_im)
// =============================================================================
`timescale 1ns/1ps

module complex_add_sub #(
    parameter integer DATA_W = 16
) (
    input  wire signed [DATA_W-1:0] a_re,
    input  wire signed [DATA_W-1:0] a_im,
    input  wire signed [DATA_W-1:0] b_re,
    input  wire signed [DATA_W-1:0] b_im,
    output wire signed [DATA_W:0]   sum_re,
    output wire signed [DATA_W:0]   sum_im,
    output wire signed [DATA_W:0]   diff_re,
    output wire signed [DATA_W:0]   diff_im
);
    wire signed [DATA_W:0] a_re_ext = {a_re[DATA_W-1], a_re};
    wire signed [DATA_W:0] a_im_ext = {a_im[DATA_W-1], a_im};
    wire signed [DATA_W:0] b_re_ext = {b_re[DATA_W-1], b_re};
    wire signed [DATA_W:0] b_im_ext = {b_im[DATA_W-1], b_im};

    assign sum_re  = a_re_ext + b_re_ext;
    assign sum_im  = a_im_ext + b_im_ext;
    assign diff_re = a_re_ext - b_re_ext;
    assign diff_im = a_im_ext - b_im_ext;
endmodule
