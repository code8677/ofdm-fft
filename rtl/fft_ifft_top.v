// =============================================================================
// Module: fft_ifft_top
// Description:
//   Unified 64-point pipelined streaming FFT/IFFT accelerator with runtime
//   per-frame mode selection (`inverse`: 0 = FFT, 1 = IFFT).
//
//   Because the SDF pipeline is strictly in-order across frames, a tiny FIFO
//   captures `inverse` at the start of each 64-sample input frame and applies
//   the matching output conjugation on the corresponding output frame — enabling
//   back-to-back FFT and IFFT frames without flushing!
// =============================================================================
`timescale 1ns/1ps

module fft_ifft_top #(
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
    input  wire                      inverse,         // 0 = FFT, 1 = IFFT (sampled on sample 0)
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
    // Track per-frame mode across pipeline (up to 8 frames in flight safely)
    reg [5:0] in_cnt;
    reg       in_inv_latched;
    reg [7:0] mode_fifo;
    reg [2:0] mode_wr_ptr;
    reg [2:0] mode_rd_ptr;

    wire in_fire  = in_valid && in_ready;
    wire out_fire = out_valid && out_ready;

    wire cur_in_inv  = (in_cnt == 6'd0) ? inverse : in_inv_latched;
    wire cur_out_inv = mode_fifo[mode_rd_ptr];

    always @(posedge clk) begin
        if (rst) begin
            in_cnt         <= 6'd0;
            in_inv_latched <= 1'b0;
            mode_fifo      <= 8'b0;
            mode_wr_ptr    <= 3'd0;
            mode_rd_ptr    <= 3'd0;
        end else begin
            if (in_fire) begin
                if (in_cnt == 6'd0) begin
                    in_inv_latched         <= inverse;
                    mode_fifo[mode_wr_ptr] <= inverse;
                    mode_wr_ptr            <= mode_wr_ptr + 3'd1;
                end
                in_cnt <= in_cnt + 6'd1;
            end
            if (out_fire && out_frame_last) begin
                mode_rd_ptr <= mode_rd_ptr + 3'd1;
            end
        end
    end

    // Conditional input conjugation
    wire signed [DATA_W:0]   neg_in_im_ext = -({in_im[DATA_W-1], in_im});
    wire signed [DATA_W-1:0] neg_in_im_sat;
    wire                     in_conj_ovf;

    fxp_saturate #(
        .IN_W   (DATA_W + 1),
        .OUT_W  (DATA_W),
        .SAT_EN (SAT_EN)
    ) u_conj_in (
        .in_data  (neg_in_im_ext),
        .out_data (neg_in_im_sat),
        .overflow (in_conj_ovf)
    );

    wire signed [DATA_W-1:0] core_in_im = cur_in_inv ? neg_in_im_sat : in_im;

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
        .in_im           (core_in_im),
        .out_valid       (out_valid),
        .out_ready       (out_ready),
        .out_re          (core_out_re),
        .out_im          (core_out_im),
        .out_frame_start (out_frame_start),
        .out_frame_last  (out_frame_last),
        .overflow        (core_ovf)
    );

    // Conditional output conjugation
    wire signed [DATA_W:0]   neg_out_im_ext = -({core_out_im[DATA_W-1], core_out_im});
    wire signed [DATA_W-1:0] neg_out_im_sat;
    wire                     out_conj_ovf;

    fxp_saturate #(
        .IN_W   (DATA_W + 1),
        .OUT_W  (DATA_W),
        .SAT_EN (SAT_EN)
    ) u_conj_out (
        .in_data  (neg_out_im_ext),
        .out_data (neg_out_im_sat),
        .overflow (out_conj_ovf)
    );

    assign out_re   = core_out_re;
    assign out_im   = cur_out_inv ? neg_out_im_sat : core_out_im;
    assign overflow = core_ovf | (out_valid & cur_out_inv & out_conj_ovf);
endmodule
