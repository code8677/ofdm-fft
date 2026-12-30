// =============================================================================
// Module: ifft_64
// Description:
//   64-point Radix-2 DIF SDF pipelined IFFT accelerator using the conjugation
//   property:
//       IFFT(X) = (1/64) * conj(FFT(conj(X)))
//
//   With default SCALE_SCHED = 6'b111111, the six stages perform a total right
//   shift of 6 bits (1/2^6 = 1/64), giving exact IFFT normalization with zero
//   extra scaling multiplier.
// =============================================================================
`timescale 1ns/1ps

module ifft_64 #(
    parameter integer DATA_W         = 16,
    parameter integer TW_W           = 16,
    parameter [5:0]   SCALE_SCHED    = 6'b111111,
    parameter integer ROUND_MODE     = 2,
    parameter integer SAT_EN         = 1,
    parameter integer BIT_REV_OUT    = 0,
    parameter integer USE_GAUSS_MULT = 0,
    parameter         TW_FILE        = "coefficients/twiddle_factors.mem"
) (
    input  wire                      clk,
    input  wire                      rst,
    input  wire                      in_valid,
    output wire                      in_ready,
    input  wire signed [DATA_W-1:0]  in_re,
    input  wire signed [DATA_W-1:0]  in_im,
    output wire                      out_valid,
    input  wire                      out_ready,
    output wire signed [DATA_W-1:0]  out_re,
    output wire signed [DATA_W-1:0]  out_im,
    output wire                      out_frame_start,
    output wire                      out_frame_last,
    output wire                      overflow
);
    // Input conjugation with saturation (handles -(-2^(W-1)) -> +(2^(W-1)-1))
    wire signed [DATA_W:0]   neg_in_im_ext = -({in_im[DATA_W-1], in_im});
    wire signed [DATA_W-1:0] conj_in_im;
    wire                     in_conj_ovf;

    fxp_saturate #(
        .IN_W   (DATA_W + 1),
        .OUT_W  (DATA_W),
        .SAT_EN (SAT_EN)
    ) u_conj_in (
        .in_data  (neg_in_im_ext),
        .out_data (conj_in_im),
        .overflow (in_conj_ovf)
    );

    wire signed [DATA_W-1:0] core_out_re;
    wire signed [DATA_W-1:0] core_out_im;
    wire                     core_ovf;

    fft_64 #(
        .DATA_W         (DATA_W),
        .TW_W           (TW_W),
        .SCALE_SCHED    (SCALE_SCHED),
        .ROUND_MODE     (ROUND_MODE),
        .SAT_EN         (SAT_EN),
        .BIT_REV_OUT    (BIT_REV_OUT),
        .USE_GAUSS_MULT (USE_GAUSS_MULT),
        .TW_FILE        (TW_FILE)
    ) u_fft_core (
        .clk             (clk),
        .rst             (rst),
        .in_valid        (in_valid),
        .in_ready        (in_ready),
        .in_re           (in_re),
        .in_im           (conj_in_im),
        .out_valid       (out_valid),
        .out_ready       (out_ready),
        .out_re          (core_out_re),
        .out_im          (core_out_im),
        .out_frame_start (out_frame_start),
        .out_frame_last  (out_frame_last),
        .overflow        (core_ovf)
    );

    // Output conjugation with saturation
    wire signed [DATA_W:0]   neg_out_im_ext = -({core_out_im[DATA_W-1], core_out_im});
    wire signed [DATA_W-1:0] conj_out_im;
    wire                     out_conj_ovf;

    fxp_saturate #(
        .IN_W   (DATA_W + 1),
        .OUT_W  (DATA_W),
        .SAT_EN (SAT_EN)
    ) u_conj_out (
        .in_data  (neg_out_im_ext),
        .out_data (conj_out_im),
        .overflow (out_conj_ovf)
    );

    assign out_re   = core_out_re;
    assign out_im   = conj_out_im;
    assign overflow = core_ovf | (out_valid & out_conj_ovf);
endmodule
