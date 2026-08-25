-- receptorfm_dsp_p.vhd
--
-- Tipos y funciones comunes a los bloques DSP añadidos por receptorFM a la
-- cadena RX/TX del bladeRF 2.0 micro.
--
-- Se mantienen en un paquete propio (y en un árbol propio, fpga/ip/receptorfm)
-- para no mezclarlos con el IP de Nuand: así una actualización del upstream no
-- machaca nada nuestro ni al revés.

library ieee;
    use ieee.std_logic_1164.all;
    use ieee.numeric_std.all;
    use ieee.math_real.all;

package receptorfm_dsp_p is

    --! Muestra compleja tal y como circula por la cadena del bladeRF: I y Q
    --! en complemento a dos, con la anchura nativa del AD9361 (12 bits con
    --! signo extendido a 16 en el datapath).
    type complex_sample_t is record
        i : signed(15 downto 0);
        q : signed(15 downto 0);
    end record;

    constant ZERO_COMPLEX_SAMPLE : complex_sample_t := (
        i => (others => '0'),
        q => (others => '0')
    );

    --! Crecimiento de bits de un CIC de N etapas, retardo diferencial M y
    --! factor de diezmado R.
    --!
    --! La ganancia de un CIC es (R*M)^N, así que el acumulador tiene que
    --! crecer N*log2(R*M) bits o desborda. Este es EL error clásico del CIC:
    --! si te quedas corto, el filtro funciona con señales pequeñas y produce
    --! basura con señales grandes — un fallo que no aparece hasta que hay
    --! una emisora fuerte cerca.
    function cic_growth_bits(n_stages : positive;
                             m_delay  : positive;
                             r_max    : positive) return positive;

    --! Saturación a `width` bits en vez de truncado.
    --!
    --! Truncar un valor que desborda le da la vuelta al signo: un pico
    --! positivo se convierte en uno negativo a fondo de escala. Suena y se ve
    --! mucho peor que un recorte limpio, y además destroza la autocorrelación
    --! en la que se apoya el análisis OFDM.
    function saturate(value : signed; width : positive) return signed;

end package receptorfm_dsp_p;

package body receptorfm_dsp_p is

    function cic_growth_bits(n_stages : positive;
                             m_delay  : positive;
                             r_max    : positive) return positive is
    begin
        return positive(integer(ceil(real(n_stages) *
                                     log2(real(r_max) * real(m_delay)))));
    end function;

    function saturate(value : signed; width : positive) return signed is
        -- 2**(width-1)-1 construido por desplazamiento en vez de con un
        -- literal entero: así no depende del rango de `integer` ni de que el
        -- compilador infiera el tipo de un agregado.
        constant MAX_VAL : signed(value'length-1 downto 0) :=
            shift_left(to_signed(1, value'length), width-1) - 1;
        constant MIN_VAL : signed(value'length-1 downto 0) :=
            -shift_left(to_signed(1, value'length), width-1);
    begin
        if value > MAX_VAL then
            return resize(MAX_VAL, width);
        elsif value < MIN_VAL then
            return resize(MIN_VAL, width);
        else
            return resize(value, width);
        end if;
    end function;

end package body receptorfm_dsp_p;
