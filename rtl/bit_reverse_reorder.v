// =============================================================================
// Module: bit_reverse_reorder
// Description:
//   Streaming double-buffered (ping-pong) bit-reversal reorder unit for 64-point
//   Radix-2 DIF FFT output.
//
//   DIF SDF outputs samples in bit-reversed order: Y[m] = X[bitrev6(m)].
//   Incoming sample m (0..63) is written into wr_bank[bitrev6(m)].
//   Once 64 samples fill wr_bank, the banks swap and rd_bank streams out
//   addresses 0..63 sequentially in natural order at 1 sample/clock with zero gap.
//
//   Also carries per-frame overflow sticky flag so overflow aligns to the frame.
// =============================================================================
`timescale 1ns/1ps

module bit_reverse_reorder #(
    parameter integer DATA_W = 16,
    parameter integer N_FFT  = 64
) (
    input  wire                      clk,
    input  wire                      rst,
    input  wire                      en,
    input  wire                      in_valid,
    input  wire signed [DATA_W-1:0]  in_re,
    input  wire signed [DATA_W-1:0]  in_im,
    input  wire                      in_overflow,
    output reg                       out_valid,
    output reg  signed [DATA_W-1:0]  out_re,
    output reg  signed [DATA_W-1:0]  out_im,
    output reg                       out_frame_start,
    output reg                       out_frame_last,
    output reg                       out_overflow
);
    // 6-bit reversal helper (N_FFT = 64)
    function [5:0] bitrev6;
        input [5:0] x;
        begin
            bitrev6 = {x[0], x[1], x[2], x[3], x[4], x[5]};
        end
    endfunction

    reg signed [DATA_W-1:0] mem0_re [0:N_FFT-1];
    reg signed [DATA_W-1:0] mem0_im [0:N_FFT-1];
    reg signed [DATA_W-1:0] mem1_re [0:N_FFT-1];
    reg signed [DATA_W-1:0] mem1_im [0:N_FFT-1];

    reg        wr_bank;
    reg [5:0]  wr_idx;
    reg        wr_ovf_acc;

    reg        rd_active;
    reg        rd_bank;
    reg [5:0]  rd_idx;
    reg        rd_ovf_latched;

    wire [5:0] wr_addr = bitrev6(wr_idx);
    wire       wr_done = in_valid && (wr_idx == 6'd63);
    wire       rd_done = rd_active && (rd_idx == 6'd63);

    integer i;
    always @(posedge clk) begin
        if (rst) begin
            wr_bank         <= 1'b0;
            wr_idx          <= 6'd0;
            wr_ovf_acc      <= 1'b0;
            rd_active       <= 1'b0;
            rd_bank         <= 1'b0;
            rd_idx          <= 6'd0;
            rd_ovf_latched  <= 1'b0;
            out_valid       <= 1'b0;
            out_re          <= {DATA_W{1'b0}};
            out_im          <= {DATA_W{1'b0}};
            out_frame_start <= 1'b0;
            out_frame_last  <= 1'b0;
            out_overflow    <= 1'b0;
            for (i = 0; i < N_FFT; i = i + 1) begin
                mem0_re[i] <= {DATA_W{1'b0}};
                mem0_im[i] <= {DATA_W{1'b0}};
                mem1_re[i] <= {DATA_W{1'b0}};
                mem1_im[i] <= {DATA_W{1'b0}};
            end
        end else if (en) begin
            // Write side: place bit-reversed sample into natural-index slot
            if (in_valid) begin
                if (wr_bank == 1'b0) begin
                    mem0_re[wr_addr] <= in_re;
                    mem0_im[wr_addr] <= in_im;
                end else begin
                    mem1_re[wr_addr] <= in_re;
                    mem1_im[wr_addr] <= in_im;
                end

                if (wr_idx == 6'd63) begin
                    wr_idx     <= 6'd0;
                    wr_bank    <= ~wr_bank;
                    wr_ovf_acc <= 1'b0;
                end else begin
                    wr_idx     <= wr_idx + 6'd1;
                    wr_ovf_acc <= wr_ovf_acc | in_overflow;
                end
            end

            // Read side: registered output stream in natural order 0..63
            if (rd_active) begin
                out_valid       <= 1'b1;
                out_re          <= (rd_bank == 1'b0) ? mem0_re[rd_idx] : mem1_re[rd_idx];
                out_im          <= (rd_bank == 1'b0) ? mem0_im[rd_idx] : mem1_im[rd_idx];
                out_frame_start <= (rd_idx == 6'd0);
                out_frame_last  <= (rd_idx == 6'd63);
                out_overflow    <= (rd_idx == 6'd63) ? rd_ovf_latched : 1'b0;

                if (rd_idx == 6'd63) begin
                    rd_idx <= 6'd0;
                    if (!wr_done)
                        rd_active <= 1'b0;
                end else begin
                    rd_idx <= rd_idx + 6'd1;
                end
            end else begin
                out_valid       <= 1'b0;
                out_frame_start <= 1'b0;
                out_frame_last  <= 1'b0;
                out_overflow    <= 1'b0;
            end

            // Bank handoff when a frame completes (overrides rd_done clear above!)
            if (wr_done) begin
                rd_active      <= 1'b1;
                rd_bank        <= wr_bank;
                rd_idx         <= 6'd0;
                rd_ovf_latched <= wr_ovf_acc | in_overflow;
            end
        end
    end
endmodule
