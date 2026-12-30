// =============================================================================
// Module: fft_64
// Description:
//   64-point Radix-2 DIF Single-path Delay Feedback (SDF) pipelined FFT core.
//
// Parameters:
//   DATA_W         : Input/output sample width (16 = Q1.15 default, 24 = Q1.23)
//   TW_W           : Twiddle width (16 or 24)
//   SCALE_SCHED    : 6-bit mask; bit s enables 1-bit right-shift (/2) in stage s.
//                    Default 6'b111111 => total scaling = 1/64 (zero overflow
//                    on unit-circle inputs, exact IFFT normalization!).
//   ROUND_MODE     : 0=trunc, 1=half-up, 2=half-to-even (default)
//   SAT_EN         : 1=saturate (default), 0=wraparound
//   BIT_REV_OUT    : 0=natural-order output via ping-pong reorder (default)
//                    1=raw bit-reversed output (lower latency & area)
//   USE_GAUSS_MULT : 0=4-mult complex mult (default), 1=3-mult Gauss
//   TW_FILE        : Path to Verilog hex twiddle ROM file (32 entries)
// =============================================================================
`timescale 1ns/1ps

module fft_64 #(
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
    // Global pipeline stall enable: freezes all stages when downstream stalls.
    wire pipe_en = (~out_valid) || out_ready;
    assign in_ready = pipe_en;

    // Inter-stage streaming buses (stage 0 input .. stage 5 output)
    wire                     st_valid [0:6];
    wire signed [DATA_W-1:0] st_re    [0:6];
    wire signed [DATA_W-1:0] st_im    [0:6];
    wire                     st_ovf   [0:6];

    assign st_valid[0] = in_valid;
    assign st_re[0]    = in_re;
    assign st_im[0]    = in_im;
    assign st_ovf[0]   = 1'b0;

    genvar s;
    generate
        for (s = 0; s < 6; s = s + 1) begin : gen_stage
            fft_sdf_stage #(
                .DATA_W         (DATA_W),
                .TW_W           (TW_W),
                .STAGE_ID       (s),
                .SCALE_EN       (SCALE_SCHED[s]),
                .ROUND_MODE     (ROUND_MODE),
                .SAT_EN         (SAT_EN),
                .USE_GAUSS_MULT (USE_GAUSS_MULT),
                .TW_FILE        (TW_FILE)
            ) u_stage (
                .clk          (clk),
                .rst          (rst),
                .en           (pipe_en),
                .in_valid     (st_valid[s]),
                .in_re        (st_re[s]),
                .in_im        (st_im[s]),
                .in_overflow  (st_ovf[s]),
                .out_valid    (st_valid[s+1]),
                .out_re       (st_re[s+1]),
                .out_im       (st_im[s+1]),
                .out_overflow (st_ovf[s+1])
            );
        end
    endgenerate

    // Optional streaming ping-pong bit-reversal reorder for natural output order
    generate
        if (BIT_REV_OUT == 0) begin : gen_natural_order
            bit_reverse_reorder #(
                .DATA_W (DATA_W),
                .N_FFT  (64)
            ) u_reorder (
                .clk             (clk),
                .rst             (rst),
                .en              (pipe_en),
                .in_valid        (st_valid[6]),
                .in_re           (st_re[6]),
                .in_im           (st_im[6]),
                .in_overflow     (st_ovf[6]),
                .out_valid       (out_valid),
                .out_re          (out_re),
                .out_im          (out_im),
                .out_frame_start (out_frame_start),
                .out_frame_last  (out_frame_last),
                .out_overflow    (overflow)
            );
        end else begin : gen_bit_rev_order
            reg [5:0] br_out_cnt;
            always @(posedge clk) begin
                if (rst)
                    br_out_cnt <= 6'd0;
                else if (pipe_en && st_valid[6])
                    br_out_cnt <= br_out_cnt + 6'd1;
            end
            assign out_valid       = st_valid[6];
            assign out_re          = st_re[6];
            assign out_im          = st_im[6];
            assign out_frame_start = st_valid[6] && (br_out_cnt == 6'd0);
            assign out_frame_last  = st_valid[6] && (br_out_cnt == 6'd63);
            assign overflow        = st_ovf[6];
        end
    endgenerate
endmodule
